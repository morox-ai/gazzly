class GazzlyError(Exception):
    pass


class GoogleAuthError(GazzlyError):
    pass


class InvalidLoginFlowError(GazzlyError):
    pass


class InviteRequiredError(GazzlyError):
    pass


class FetchError(GazzlyError):
    def __init__(self, message: str, temporary: bool = False) -> None:
        super().__init__(message)
        self.temporary = temporary


class ParseError(GazzlyError):
    pass


class SourceNotFoundError(GazzlyError):
    pass


class SourceLimitError(GazzlyError):
    pass


class EmbeddingError(GazzlyError):
    pass


class CodexError(GazzlyError):
    pass


class CodexTimeoutError(CodexError):
    pass


class ArticleNotFoundError(GazzlyError):
    pass


class EditionNotFoundError(GazzlyError):
    pass


class EditionPostponedError(GazzlyError):
    pass


class NoNewsError(EditionPostponedError):
    pass


class RejectedInputError(EmbeddingError):
    pass
