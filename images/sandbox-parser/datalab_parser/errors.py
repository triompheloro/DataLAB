# SPDX-License-Identifier: AGPL-3.0-or-later
"""The errors a parse reports to the user: a stable code, the row and column where they are known
and a short detail. No cell value is ever put in an error."""


class ParseError(Exception):
    def __init__(
        self,
        code: str,
        detail: str = "",
        *,
        row: int | None = None,
        column: str | None = None,
    ) -> None:
        super().__init__(code)
        self.code = code
        self.detail = detail
        self.row = row
        self.column = column

    def as_report(self) -> dict[str, object]:
        error: dict[str, object] = {"code": self.code, "detail": self.detail[:200]}
        if self.row is not None:
            error["row"] = self.row
        if self.column is not None:
            error["column"] = self.column[:255]
        return error
