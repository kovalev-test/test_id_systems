import json
import logging
import os
from collections.abc import Callable
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

import allure
import pytest
from pytest import StashKey

from inn.model import Person
from inn.settings import required, seconds
from inn.soap import Client

BROWSER = StashKey()
RUN_ID = StashKey[str]()


def pytest_addoption(parser):
    parser.addoption("--live", action="store_true", help="Run integration tests on the configured stand")


def pytest_configure(config: pytest.Config) -> None:
    worker_data = getattr(config, "workerinput", {})
    config.stash[RUN_ID] = worker_data.get("testrunuid") or uuid4().hex
    workers = config.getoption("numprocesses", default=0)
    if config.getoption("--live") and workers:
        raise pytest.UsageError("Общий стенд запускается последовательно. Используйте -n 0.")


def pytest_collection_modifyitems(config, items):
    # Без явного запуска стендовых сценариев не обращаемся к внешней системе.
    if not config.getoption("--live"):
        for item in items:
            if any(item.get_closest_marker(m) for m in ("ui", "api", "e2e")):
                item.add_marker(pytest.mark.skip(reason="integration test requires --live"))


@pytest.fixture
def api():
    """Создаёт клиент для SOAP-вызовов к тестовому стенду.

    Параметры: аргументов нет. Адрес и учётные данные берутся из
    SOAP_URL, SOAP_USER и SOAP_PASSWORD, сетевой таймаут — из HTTP_TIMEOUT.

    Возвращает:
        Client: настроенный SOAP-клиент для текущего теста.
    """
    # URL и учётные данные SOAP берём из окружения в момент запуска теста.
    return Client(required("SOAP_URL"), required("SOAP_USER"), required("SOAP_PASSWORD"),
                  seconds("HTTP_TIMEOUT", 20))


@pytest.fixture
def timing():
    """Читает параметры опроса статуса из окружения.

    Параметры: аргументов нет. Используются FINAL_TIMEOUT и POLL_INTERVAL.

    Возвращает:
        tuple[float, float]: общий таймаут и интервал опроса в секундах,
        в указанном порядке. По умолчанию — 660 и 10 секунд.
    """
    # Используем отдельные настройки для общего таймаута и интервала между проверками.
    return seconds("FINAL_TIMEOUT", 660), seconds("POLL_INTERVAL", 10)


@pytest.fixture
def browser(request):
    """Запускает отдельную сессию Chrome для браузерного теста.

    Параметры:
        request (pytest.FixtureRequest): контекст текущего теста, в котором
            сохраняется драйвер для создания скриншота при сбое.

    Передаёт через yield:
        webdriver.Chrome: настроенный WebDriver. После теста фикстура
        закрывает сессию браузера.
    """
    from selenium import webdriver
    from selenium.webdriver.chrome.service import Service

    # Настраиваем отдельную сессию Chrome для каждого браузерного теста.
    options = webdriver.ChromeOptions()
    options.add_argument("--window-size=1600,1000")
    if os.getenv("HEADLESS", "1") != "0":
        options.add_argument("--headless")
    # Для HTTP-стенда отключаем автоматический переход Chrome на HTTPS.
    if os.getenv("UI_URL", "").startswith("http://"):
        options.add_argument("--disable-features=HttpsUpgrades,HttpsFirstBalancedModeAutoEnable")
    if os.getenv("CHROME_NO_SANDBOX") == "1":
        options.add_argument("--no-sandbox")
    if binary := os.getenv("CHROME_BINARY"):
        options.binary_location = binary

    # Контекстный менеджер завершает сессию браузера по окончании теста.
    with webdriver.Chrome(options=options, service=Service(os.getenv("CHROMEDRIVER"))) as driver:
        driver.set_page_load_timeout(seconds("UI_TIMEOUT", 15))
        # Сохраняем ссылку на браузер, чтобы снять экран даже при ошибке входа.
        request.node.stash[BROWSER] = driver
        yield driver


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    result = yield
    report = result.get_result()
    browser = item.stash.get(BROWSER, None)
    # Снимаем экран при ошибке подготовки или выполнения, пока браузер открыт.
    if report.failed and report.when in {"setup", "call"} and browser:
        from selenium.common.exceptions import WebDriverException

        run_id = item.config.stash[RUN_ID]
        worker = os.getenv("PYTEST_XDIST_WORKER", "main")
        test_id = sha256(item.nodeid.encode()).hexdigest()[:12]
        dest = Path("artifacts/screenshots") / run_id / worker / f"{test_id}-{report.when}.png"
        try:
            # Скрываем поле пароля перед созданием снимка.
            browser.execute_script("""
                document.querySelectorAll('input[type=password]').forEach(
                    field => field.style.visibility = 'hidden');
            """)
            # Один и тот же PNG прикрепляем к Allure и сохраняем на диске.
            image = browser.get_screenshot_as_png()
            allure.attach(image, name="Скриншот при падении", attachment_type=allure.attachment_type.PNG)
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(image)
            logging.info("Screenshot: %s", dest)
        # Ошибка скриншота не должна скрывать исходную причину падения теста.
        except (OSError, WebDriverException):
            logging.warning("Failed to capture screenshot", exc_info=True)


@pytest.fixture
def documents(browser):
    """Входит на стенд и открывает журнал запросов проверки ИНН ФЛ.

    Параметры:
        browser (webdriver.Chrome): WebDriver из фикстуры browser.
        Адрес и учётные данные берутся из UI_URL, UI_USER и UI_PASSWORD.

    Возвращает:
        Documents: объект открытого журнала для работы с документами.
    """
    from inn.pages import Login
    return Login(browser).open_documents(required("UI_URL"), required("UI_USER"), required("UI_PASSWORD"))


@pytest.fixture
def record_document(request: pytest.FixtureRequest) -> Callable[[str, str], None]:
    """Подготавливает запись идентификаторов созданных документов в JSONL.

    Параметры:
        request (pytest.FixtureRequest): контекст, по которому определяется
            каталог прогона и файл текущего теста.

    Возвращает:
        Callable[[str, str], None]: функция record(source, document_id)
        принимает источник документа ("soap" или "ui") и его идентификатор,
        добавляет запись в реестр и возвращает None.
    """
    run_id = request.config.stash[RUN_ID]
    worker = os.getenv("PYTEST_XDIST_WORKER", "main")
    name = sha256(request.node.nodeid.encode()).hexdigest()[:12]
    path = Path("artifacts/created-documents") / run_id / worker / f"{name}.jsonl"

    def record(source: str, document_id: str) -> None:
        # Реестр нужен для адресной уборки тестовых документов на стороне стенда.
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as file:
            file.write(json.dumps({"source": source, "document_id": document_id}) + "\n")

    return record


@pytest.fixture
def submit_document(api: Client, record_document: Callable[[str, str], None]) -> Callable[[Person], str]:
    """Подготавливает отправку SOAP-запроса с регистрацией документа.

    Параметры:
        api (Client): настроенный SOAP-клиент.
        record_document (Callable[[str, str], None]): функция записи в реестр.

    Возвращает:
        Callable[[Person], str]: функция submit(person) принимает реквизиты
        физлица, отправляет запрос, проверяет приём в очередь, записывает
        документ в реестр и возвращает идентификатор запроса.
    """
    def submit(person: Person) -> str:
        document_id = api.call(person=person).accepted_id()
        record_document("soap", document_id)
        return document_id

    return submit


@pytest.fixture
def create_document(documents, record_document: Callable[[str, str], None]) -> Callable[[Person], str]:
    """Подготавливает создание документа в UI с регистрацией в реестре.

    Параметры:
        documents (Documents): объект открытого журнала.
        record_document (Callable[[str, str], None]): функция записи в реестр.

    Возвращает:
        Callable[[Person], str]: функция create(person) принимает реквизиты
        физлица, создаёт документ со статусом «Новый», записывает его
        в реестр и возвращает идентификатор.
    """
    def create(person: Person) -> str:
        document_id = documents.create(person)
        record_document("ui", document_id)
        return document_id

    return create
