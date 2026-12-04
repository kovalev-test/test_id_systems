import pytest
from selenium.common.exceptions import TimeoutException
from selenium.webdriver.common.by import By

from inn.pages import Documents

pytestmark = pytest.mark.smoke


class Cell:
    def __init__(self, value):
        self.text = value

    def get_property(self, name):
        assert name == "textContent"
        return self.text


class Row:
    def __init__(self, values):
        self.cells = [Cell(value) for value in values]

    def find_elements(self, by, selector):
        assert (by, selector) == (By.TAG_NAME, "td")
        return self.cells


class Journal:
    def find_elements(self, by, selector):
        assert by == By.CSS_SELECTOR
        if selector == ".v-table-header-cell":
            return [Cell(name) for name in ("Статус", "ИНН", "Ид", "Статус")]
        assert selector == Documents.ROWS
        return [Row(("Новый", "123", "456", "0"))]


def test_document_is_selected_by_id_and_named_status():
    journal = Documents(Journal())
    journal.timeout = 0

    # Значение в столбце ИНН не должно совпадать с критерием по идентификатору.
    with pytest.raises(TimeoutException, match="Ожидалась строка"):
        journal.wait_for_row("123", {"Статус": "Новый"})

    _, data = journal.wait_for_row("456", {"Статус": "Новый"})
    assert data == {"Статус": "Новый", "ИНН": "123", "Ид": "456"}
