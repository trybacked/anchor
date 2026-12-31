"""Typed model output: request a schema, validate the reply, repair when needed.

Native structured output makes malformed JSON rare but not impossible, and it does
not enforce everything a schema says. Every reply is therefore validated with
Pydantic. A reply that fails validation is sent back once or twice with the precise
validation errors, which fixes almost every remaining case.
"""

from __future__ import annotations

from collections.abc import Sequence

from pydantic import BaseModel, ValidationError

from ..errors import ModelRefused, StructuredOutputError
from .base import Attachment, ChatModel, ChatRequest, Checkpoint, UsageLedger
from .schema import parse_json, strict_schema

MAX_OUTPUT_TOKENS = 64_000
_FIRST_LENGTH_RETRY = 16_000


def _problems(error: Exception) -> str:
    if isinstance(error, ValidationError):
        lines = [
            f"- {'.'.join(str(p) for p in item['loc']) or '(root)'}: {item['msg']}"
            for item in error.errors(include_input=False, include_url=False)[:12]
        ]
        return "\n".join(lines)
    return f"- {error}"


def generate[T: BaseModel](
    chat: ChatModel,
    *,
    system: str,
    prompt: str,
    output: type[T],
    name: str | None = None,
    attachments: Sequence[Attachment] = (),
    ledger: UsageLedger | None = None,
    checkpoint: Checkpoint | None = None,
    attempts: int = 3,
    max_output_tokens: int | None = None,
) -> T:
    """Return a validated ``output`` instance or raise :class:`StructuredOutputError`."""
    schema = strict_schema(output)
    schema_name = name or output.__name__
    current_prompt = prompt
    budget = max_output_tokens
    for _ in range(attempts):
        response = chat.complete(
            ChatRequest(
                system=system,
                prompt=current_prompt,
                schema=schema,
                schema_name=schema_name,
                attachments=tuple(attachments),
                max_output_tokens=budget,
                checkpoint=checkpoint,
            )
        )
        if ledger is not None:
            ledger.add(response.usage)
        if response.finish == "refusal":
            raise ModelRefused("The model declined to answer this request.")
        if response.finish == "length":
            # The reply was cut off: more room helps, repeating the same request does not.
            budget = min(MAX_OUTPUT_TOKENS, (budget or _FIRST_LENGTH_RETRY // 2) * 2)
            continue
        try:
            return output.model_validate(parse_json(response.text))
        except (ValueError, ValidationError) as error:
            current_prompt = (
                f"{prompt}\n\n"
                "Your previous reply was rejected because it did not match the required "
                f"schema:\n{_problems(error)}\n"
                "Reply again with one corrected JSON object."
            )
    raise StructuredOutputError("The model did not return output in the required format.")
