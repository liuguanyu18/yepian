from __future__ import annotations


class EvaluationError(Exception):
    """服务内部可预期错误的基类。

    API 层和 EvaluationService 会把这些异常转换成稳定的 error_code。
    这样调用方不需要理解 Python 异常类型，只看错误码即可定位问题。
    """

    error_code = "INTERNAL_ERROR"

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class ExeNotFoundError(EvaluationError):
    error_code = "EXE_NOT_FOUND"


class ProcessStartError(EvaluationError):
    error_code = "PROCESS_START_FAILED"


class DefaultInputInvalidError(EvaluationError):
    error_code = "DEFAULT_INPUT_INVALID"


class InputValidationError(EvaluationError):
    """调用方提交的字段、类型或参数编码不符合默认模板。"""

    error_code = "INPUT_VALIDATION_ERROR"


class GridSizeExceededError(EvaluationError):
    """参数笛卡尔积超过服务端允许的最大执行点数。"""

    error_code = "GRID_SIZE_EXCEEDED"


class OutputNotFoundError(EvaluationError):
    error_code = "OUTPUT_NOT_FOUND"


class OutputInvalidError(EvaluationError):
    error_code = "OUTPUT_INVALID"
