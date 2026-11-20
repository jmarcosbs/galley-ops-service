from pathlib import Path

from ai.model_factory import build_order_model
from ai.schemas import MenuSnapshot, ParseResult


def parse_order(text: str, menu: MenuSnapshot) -> ParseResult:
    if not text.strip():
        return ParseResult(status="needs_retry", reason="empty_transcript")
    prompt = (
        Path(__file__).with_name("prompts").joinpath("order_parser.txt").read_text()
    )
    model = build_order_model().with_structured_output(ParseResult)
    result = model.invoke(
        [
            ("system", prompt + "\nCARDÁPIO:\n" + menu.model_dump_json()),
            ("human", text),
        ]
    )
    return ParseResult.model_validate(result)
