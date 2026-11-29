class BusinessError(Exception):
    def __init__(self, code: str, message: str, status: int = 409, field: str | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.status = status
        self.field = field


def invalid(message: str, field: str) -> BusinessError:
    return BusinessError("validation_error", message, 422, field)


def missing(resource: str) -> BusinessError:
    return BusinessError("not_found", f"{resource} was not found.", 404)
