import logging
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import cast
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from xml.etree import ElementTree as ET

from lxml import etree

from inn.model import Person
from inn.poll import until

SOAP = "http://schemas.xmlsoap.org/soap/envelope/"
CUSTOMER = "http://www.id-sys.ru/schemas/idbank/customer/2015/0.01/"
COMMON = "http://www.id-sys.ru/schemas/idbank/common/2012/0.01/"
WSSE = "http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-wssecurity-secext-1.0.xsd"
PASSWORD_TYPE = "http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-username-token-profile-1.0#PasswordText"
QUEUED = "Запрос помещен в очередь СМЭВ"
MATCH = "Сведения соответствуют"
log = logging.getLogger(__name__)


def child(parent: ET.Element, namespace: str, name: str, text: str | None = None, **attrs: str) -> ET.Element:
    element = ET.SubElement(parent, f"{{{namespace}}}{name}", attrs)
    element.text = text
    return element


def envelope(user: str, password: str, person: Person | None = None, query_id: str | None = None) -> bytes:
    # Передаём либо реквизиты нового документа, либо идентификатор ранее созданного.
    if (person is None) == (query_id is None):
        raise ValueError("Supply either person or query_id")
    root = ET.Element(f"{{{SOAP}}}Envelope")
    # Помещаем учётные данные WS-Security в заголовок SOAP.
    header = child(root, SOAP, "Header")
    security = child(header, WSSE, "Security", **{f"{{{SOAP}}}mustUnderstand": "1"})
    token = child(security, WSSE, "UsernameToken")
    child(token, WSSE, "Username", user)
    child(token, WSSE, "Password", password, Type=PASSWORD_TYPE)
    # Тип запроса INN_MATCH одинаков для отправки и проверки статуса.
    request = child(child(root, SOAP, "Body"), CUSTOMER, "LookupCustomersRq")
    child(child(request, CUSTOMER, "DataFilter"), CUSTOMER, "FilterItem", "INN_MATCH")
    customer = child(child(request, CUSTOMER, "Customers"), CUSTOMER, "Customer")
    # Для опроса передаём только queryID, для отправки — реквизиты документа.
    if query_id is not None:
        child(customer, CUSTOMER, "queryID", query_id)
    elif person is not None:
        # Пропускаем пустые части ФИО. Отсутствие фамилии проверяется негативным сценарием.
        fio = child(customer, CUSTOMER, "FIO")
        for name, value in (
            ("Surname", person.surname),
            ("FirstName", person.first),
            ("Patronymic", person.middle),
        ):
            if value:
                child(fio, COMMON, name, value)
        child(customer, CUSTOMER, "INN", person.inn)
        # Код 21 в справочнике соответствует паспорту гражданина РФ.
        doc = child(customer, CUSTOMER, "Identification", type="21")
        for name, value in [("Series", person.series), ("Number", person.number), ("DeptCode", person.dept),
                            ("Issued", person.issued), ("Issuer", person.issuer)]:
            child(doc, COMMON, name, value)
    return cast(bytes, ET.tostring(root, encoding="utf-8", xml_declaration=True))


class SoapFault(Exception):
    pass


@dataclass(frozen=True)
class Reply:
    request_id: str | None
    status: str | None
    name: str | None
    errors: tuple[tuple[str | None, str], ...]

    def accepted_id(self) -> str:
        # Проверяем постановку в очередь и наличие идентификатора для опроса.
        assert self.status == "OK" and self.name == QUEUED and not self.errors, self
        assert self.request_id and self.request_id.isdigit(), self
        return self.request_id


class SoapContractError(ValueError):
    """Ответ не соответствует SOAP-контракту сервиса."""


SCHEMAS = Path(__file__).resolve().parents[1] / "schemas"
XSD = "http://www.w3.org/2001/XMLSchema"


@cache
def response_schema() -> etree.XMLSchema:
    # Тип ответа определён в XSD, а глобальный элемент объявлен в WSDL.
    wsdl = etree.parse(str(SCHEMAS / "idbank_1.wsdl"))
    declaration = wsdl.find(f".//{{{XSD}}}element[@name='LookupCustomersRs']")
    if declaration is None or (response_type := declaration.get("type")) is None:
        raise RuntimeError("В WSDL отсутствует объявление LookupCustomersRs")
    schema = etree.parse(str(SCHEMAS / "idbank_customers.xsd"), etree.XMLParser(no_network=True))
    etree.SubElement(schema.getroot(), f"{{{XSD}}}element", name="LookupCustomersRs", type=response_type)
    return etree.XMLSchema(schema)


def decode(raw: bytes) -> Reply:
    try:
        root = etree.fromstring(raw, etree.XMLParser(resolve_entities=False, no_network=True))
    except etree.XMLSyntaxError as exc:
        raise SoapContractError("Некорректный XML в SOAP-ответе") from exc
    if root.tag != f"{{{SOAP}}}Envelope" or root.getroottree().docinfo.doctype:
        raise SoapContractError("Ожидался SOAP 1.1 Envelope без DTD")
    tags = [element.tag for element in root if isinstance(element.tag, str)]
    if tags not in ([f"{{{SOAP}}}Body"], [f"{{{SOAP}}}Header", f"{{{SOAP}}}Body"]):
        raise SoapContractError("SOAP Envelope должен содержать один Body и необязательный Header")
    body = root.find(f"{{{SOAP}}}Body")
    if body is None or sum(isinstance(element.tag, str) for element in body) != 1:
        raise SoapContractError("SOAP Body должен содержать один результат или Fault")
    # Ошибку вызова SOAP обрабатываем отдельно от прикладных ошибок ответа.
    fault = body.find(f"{{{SOAP}}}Fault")
    if fault is not None:
        code, message = fault.findtext("faultcode"), fault.findtext("faultstring")
        if not code or not message:
            raise SoapContractError("SOAP Fault должен содержать faultcode и faultstring")
        raise SoapFault(f"{code} {message}")
    response = body.find(f"{{{CUSTOMER}}}LookupCustomersRs")
    if response is None:
        raise SoapContractError("Отсутствует LookupCustomersRs")
    if not response_schema().validate(response):
        error = response_schema().error_log.last_error
        raise SoapContractError(f"Ответ не соответствует XSD (код {error.type_name if error else 'UNKNOWN'})")
    # Ошибки могут находиться на разных уровнях ответа, поэтому собираем все элементы Error.
    errors = tuple((e.findtext(f"{{{COMMON}}}code"), (e.findtext(f"{{{COMMON}}}message") or ""))
                   for e in response.iter(f"{{{COMMON}}}Error"))
    result = response.find(f".//{{{CUSTOMER}}}INNMatchResults")
    if result is None:
        return Reply(None, None, None, errors)
    return Reply(result.get("requestID"), result.get("objectStatus"), result.get("statusName"), errors)


class Client:
    def __init__(self, url: str, user: str, password: str, timeout: float) -> None:
        self.url, self.user, self.password, self.timeout = url, user, password, timeout

    def call(
        self, *, person: Person | None = None, query_id: str | None = None,
        remaining: float | None = None,
    ) -> Reply:
        data = envelope(self.user, self.password, person, query_id)
        # Логируем операцию без тела запроса с паролем и реквизитами.
        log.info("SOAP LookupCustomers: %s", f"queryID={query_id}" if query_id else "submit")
        request = Request(self.url, data, {"Content-Type": "text/xml; charset=utf-8",
                                          "SOAPAction": f'"{CUSTOMER}LookupCustomers"'})
        try:
            # При опросе ограничиваем сетевое ожидание остатком общего таймаута.
            with urlopen(request, timeout=min(self.timeout, remaining or self.timeout)) as response:
                raw: bytes = response.read()
        except HTTPError as exc:
            with exc:
                raw = exc.read()
            if exc.code in (401, 403):
                raise SoapFault(f"HTTP {exc.code}") from exc
            try:
                # Извлекаем SOAP Fault из тела ошибки или сохраняем исходный HTTPError.
                decode(raw)
            except SoapContractError:
                pass
            raise
        reply = decode(raw)
        log.info("SOAP response: id=%s status=%s name=%s codes=%s", reply.request_id,
                 reply.status, reply.name, [code for code, _ in reply.errors])
        return reply

    def final(self, query_id: str, timeout: float, interval: float) -> Reply:
        def finished(reply: Reply) -> bool:
            # Стенд обозначает очередь латинским OK или кириллическим ОК. В обоих случаях продолжаем опрос.
            if reply.status in {"OK", "ОК"} and reply.name == QUEUED and not reply.errors:
                return False
            # Неожиданный ответ показываем сразу, чтобы не скрыть его за таймаутом.
            if reply.status not in {"OK", "INVALID", "ERROR"}:
                raise AssertionError(f"Unexpected reply for {query_id}: {reply}")
            return True

        return until(lambda remaining: self.call(query_id=query_id, remaining=remaining),
                     finished, timeout, interval, f"SOAP queryID={query_id}")
