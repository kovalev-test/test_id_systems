import logging
from datetime import date
import allure
from selenium.common.exceptions import StaleElementReferenceException
from selenium.webdriver import ActionChains, Keys
from selenium.webdriver.common.by import By
from selenium.webdriver.remote.webelement import WebElement
from selenium.webdriver.support import expected_conditions as ec
from selenium.webdriver.support.ui import WebDriverWait
from inn.poll import until
from inn.settings import seconds

log = logging.getLogger(__name__)


class Page:
    def __init__(self, driver):
        self.driver = driver
        self.timeout = seconds("UI_TIMEOUT", 15)

    def wait(self, condition, message="", timeout=None):
        # Во время обновления Vaadin заменяет элементы таблицы. В этом случае повторяем проверку.
        return WebDriverWait(
            self.driver, self.timeout if timeout is None else timeout,
            ignored_exceptions=(StaleElementReferenceException,),
        ).until(condition, message)

    def visible(self, selector):
        return self.wait(ec.visibility_of_element_located((By.CSS_SELECTOR, selector)))

    def click_text(self, text):
        # Ищем действие по точной подписи и пропускаем скрытые экземпляры элемента.
        locator = (By.XPATH, f'//*[normalize-space(text())="{text}"]')
        def clickable(driver):
            return next((element for element in driver.find_elements(*locator)
                         if element.is_displayed() and element.is_enabled()), False)
        target = self.wait(clickable, f"Действие «{text}» недоступно")
        # Кликаем в координаты подписи: в Vaadin событие может принимать окружающая кнопка.
        ActionChains(self.driver).click(target).perform()

    def fill(self, selector, text):
        field = self.visible(selector)
        # Выделяем прежнее значение, чтобы заменить его или очистить поле.
        field.send_keys(Keys.CONTROL, "a")
        if text:
            field.send_keys(text)
        else:
            field.send_keys(Keys.BACKSPACE)
        # Уход с поля передаёт изменённое значение Vaadin.
        field.send_keys(Keys.TAB)

    def wait_idle(self, timeout=None):
        # Ждём, пока Vaadin применит ответ сервера и закончит обновление интерфейса.
        self.wait(lambda driver: driver.execute_script("""
            return window.vaadin && Object.values(window.vaadin.clients)
                .every(client => !client.isActive());
        """), "Vaadin не завершил обновление", timeout=timeout)


class Login(Page):
    def open_documents(self, url, user, password):
        log.info("Вход в UI и открытие журнала ФНС")
        # Вводим учётные данные внутри шага. Allure не получает их как параметры шага.
        with allure.step("Войти в систему"):
            self.driver.get(url)
            self.visible("input[type=text]").send_keys(user)
            self.visible("input[type=password]").send_keys(password)
            self.click_text("Войти")
        with allure.step("Открыть журнал «Запрос проверки ИНН ФЛ»"):
            self.click_text("ФНС")
            self.click_text("Запрос проверки ИНН ФЛ")
            documents = Documents(self.driver)
            # Кнопка создания подтверждает, что журнал открыт и готов к действиям.
            documents.visible(Documents.CREATE_ICON)
        return documents


class Filters(Page):
    @allure.step("Применить фильтры журнала")
    def apply(self, number="", surname=""):
        log.info("Применение фильтров журнала")
        # Дожидаемся обработки каждого поля, прежде чем отправить фильтры на сервер.
        for field, value in [("DUL_NUMBER", number), ("LAST_NAME", surname)]:
            self.fill(f'input[id$="{field}"]', value)
            self.wait_idle()
        self.click_text("Применить")
        self.wait_idle()


class Form(Page):
    @allure.step("Заполнить реквизиты и проверить тип документа")
    def fill_person(self, person):
        log.info("Заполнение реквизитов документа")
        for field, value in [("PERSON_INN", person.inn), ("LAST_NAME", person.surname),
                             ("FIRST_NAME", person.first), ("SECOND_NAME", person.middle),
                             ("DUL_SERIAL", person.series), ("DUL_NUMBER", person.number),
                             ("DUL_EMITENT_NAME", person.issuer), ("DUL_DEPT_CODE", person.dept)]:
            self.fill("#" + field, value)
        # Проверяем тип документа по умолчанию и вводим дату в формате формы.
        assert self.visible("#DOC_NAME input").get_property("value") == "ПасРФ"
        self.fill("#DUL_DATE input", date.fromisoformat(person.issued).strftime("%d.%m.%Y"))

    @allure.step("Сохранить документ")
    def save(self):
        log.info("Сохранение документа")
        self.click_text("Сохранить")
        self.wait_idle()

    @allure.step("Закрыть форму документа")
    def close(self):
        self.click_text("Закрыть")
        self.visible(Documents.CREATE_ICON)

    def validation_message(self):
        # Vaadin показывает детали проверки в текстовом поле окна предупреждения.
        return self.visible(".v-window textarea").get_property("value")


class SendMenu(Page):
    @allure.step("Отправить документ через контекстное меню")
    def send(self, row):
        log.info("Отправка выбранного документа через контекстное меню")
        # Контекстное меню открываем именно у выбранной строки документа.
        ActionChains(self.driver).context_click(row).perform()
        self.click_text("Отправить")


class Documents(Page):
    CREATE_ICON = 'img[src$="/page_white.png"]'
    ROWS = "tr.v-table-row, tr.v-table-row-odd"

    def __init__(self, driver):
        super().__init__(driver)
        self.filters = Filters(driver)
        self.menu = SendMenu(driver)

    @allure.step("Открыть форму нового документа")
    def new(self):
        ActionChains(self.driver).click(self.visible(self.CREATE_ICON)).perform()
        form = Form(self.driver)
        # Появление поля ИНН означает, что форма создания загрузилась.
        form.visible("#PERSON_INN")
        return form

    def rows(self):
        return self.driver.find_elements(By.CSS_SELECTOR, self.ROWS)

    def records(self) -> list[tuple[WebElement, dict[str, str]]]:
        # Сопоставляем ячейки с заголовками, чтобы перестановка столбцов не меняла проверку.
        headers = self.driver.find_elements(By.CSS_SELECTOR, ".v-table-header-cell")
        names = [header.get_property("textContent").strip() for header in headers]
        rows = []
        for row in self.rows():
            cells = row.find_elements(By.TAG_NAME, "td")
            if len(cells) != len(names):
                raise AssertionError("Число ячеек не совпадает с числом заголовков журнала")
            values = {}
            for name, cell in zip(names, cells, strict=True):
                value = cell.text
                # В журнале два столбца «Статус»: числовой код и текстовое состояние.
                if name != "Статус" or (value and not value.isdecimal()):
                    values[name] = value
            rows.append((row, values))
        return rows

    @allure.step("Создать документ со статусом «Новый»")
    def create(self, person):
        form = self.new()
        form.fill_person(person)
        form.save()
        # После сохранения редактор остаётся открыт. Закрываем его, чтобы вернуться к журналу.
        form.close()
        self.filters.apply(number=person.number, surname=person.surname)
        _, values = self.wait_for_row(person.number, {"Статус": "Новый"}, column="Номер ДУЛ")
        return values["Ид"]

    def wait_for_row(self, value, expected=None, *, column="Ид"):
        expected = expected or {}

        def match(_):
            matches = [(row, record) for row, record in self.records() if record.get(column) == value]
            if len(matches) == 1 and all(matches[0][1].get(key) == val for key, val in expected.items()):
                return matches[0]
            return False

        return self.wait(match, f"Ожидалась строка с {column}={value!r} и полями {expected!r}")

    def final_status(self, document_id, expected, timeout, interval):
        def read(remaining):
            refresh = self.driver.find_element(By.CSS_SELECTOR, 'img[src$="/database_refresh.png"]')
            ActionChains(self.driver).click(refresh).perform()
            self.wait_idle(timeout=min(self.timeout, remaining))
            matches = [record for _, record in self.records() if record.get("Ид") == document_id]
            return matches[0] if len(matches) == 1 else {}

        terminal = {expected, "Ошибка", "Ошибка отправки"}
        return until(read, lambda record: record.get("Статус") in terminal,
                     timeout, interval, f"Статус документа {document_id} в UI")
