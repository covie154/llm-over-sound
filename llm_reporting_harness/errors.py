class ReportingError(Exception):
    pass


class UnknownStudyTypeError(ReportingError):
    pass


class ModelProviderError(ReportingError):
    pass


class ModelOutputValidationError(ReportingError):
    pass

