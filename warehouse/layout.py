"""The physical floor: a 5x5 grid, columns A-E, rows 1-5. A1 is the transfer point."""
import re

COLUMNS = "ABCDE"
ROWS = (1, 2, 3, 4, 5)
TRANSFER_POINT = "A1"
ALL_LOCATIONS = [f"{col}{row}" for row in ROWS for col in COLUMNS]  # row by row: A1, B1, ... E5
STORAGE_LOCATIONS = [code for code in ALL_LOCATIONS if code != TRANSFER_POINT]  # 24 of them
TOTAL_STORAGE = len(STORAGE_LOCATIONS)

_CODE_RE = re.compile(r"^[A-E][1-5]$")


class InvalidLocation(ValueError):
    """The text is not a usable storage location."""


def parse_storage_location(raw):
    """' b2 ' -> 'B2'. Rejects anything that is not one of the 24 storage locations."""
    code = str(raw).strip().upper()
    if not _CODE_RE.match(code):
        raise InvalidLocation("Location must be a column A-E followed by a row 1-5, for example B2.")
    if code == TRANSFER_POINT:
        raise InvalidLocation("A1 is the transfer point and cannot hold stock. Choose another location.")
    return code
