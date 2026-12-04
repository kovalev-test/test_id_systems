from dataclasses import dataclass


@dataclass(frozen=True)
class Person:
    # По умолчанию используем контрольные реквизиты для положительного ответа ФНС.
    surname: str = "ЧАХЛОВ"
    first: str = "ПЕТР"
    middle: str = "АЛЕКСЕЕВИЧ"
    inn: str = "010205004656"
    series: str = "2202"
    number: str = "919928"
    dept: str = "000-000"
    issued: str = "2002-11-16"
    issuer: str = "АРОВД"
