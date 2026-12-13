from pathlib import Path

from ai.model_factory import build_order_model
from ai.schemas import MenuSnapshot, ParseResult
from ai.table_area import resolve_table_area


def parse_order(text: str, menu: MenuSnapshot) -> ParseResult:
    if not text.strip():
        return ParseResult(status="needs_retry", reason="empty_transcript")
    prompt = (
        Path(__file__).with_name("prompts").joinpath("order_parser.txt").read_text()
    )
    model = build_order_model().with_structured_output(
        ParseResult, method="function_calling"
    )
    result = model.invoke(
        [
            ("system", prompt + "\nCARDÁPIO:\n" + menu.model_dump_json()),
            ("human", text),
        ]
    )
    result = ParseResult.model_validate(result)
    if result.status == "ready":
        outside = resolve_table_area(text)
        if outside is None:
            return ParseResult(status="needs_retry", reason="ambiguous_table_area")
        result = result.model_copy(update={"is_outside": outside})
    return result
