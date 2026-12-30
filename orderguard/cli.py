"""Runnable CLI entrypoint demonstrating persistent sessions, Secret Manager, and HITL."""

from __future__ import annotations

import argparse
import asyncio
import os
import uuid

from google.adk.runners import Runner
from google.genai import types

from orderguard.agent import build_app
from orderguard.config.secrets import SecretAccessError, SecretProvider
from orderguard.config.settings import get_settings
from orderguard.memory.session_factory import build_memory_service, build_session_service
from orderguard.observability.logging import get_logger
from orderguard.observability.tracing import traced_span

logger = get_logger("cli")


async def run_interactive_turn(prompt: str, *, user_id: str, session_id: str) -> str:
    """Execute one traced, persistent-session turn through the ADK `Runner`."""
    settings = get_settings()

    if not settings.google_genai_use_vertexai:
        provider = SecretProvider(project_id=settings.gcp_project_id)
        try:
            api_key = provider.get_secret(
                settings.gemini_api_key_secret_name,
                env_var="GEMINI_API_KEY",
                required=True,
            )
            if api_key:
                os.environ["GEMINI_API_KEY"] = api_key
        except SecretAccessError as exc:
            logger.error("secret_resolution_failed", error=str(exc))
            raise SystemExit(2) from exc

    adk_app = build_app(settings)
    session_service = build_session_service(settings)
    memory_service = build_memory_service(settings)
    runner = Runner(
        app=adk_app,
        session_service=session_service,
        memory_service=memory_service,
        auto_create_session=True,
    )

    chunks: list[str] = []
    with traced_span(
        "orderguard.cli.turn",
        attributes={"orderguard.user_id": user_id, "orderguard.session_id": session_id},
    ):
        user_message = types.Content(role="user", parts=[types.Part(text=prompt)])
        async for event in runner.run_async(
            user_id=user_id,
            session_id=session_id,
            new_message=user_message,
        ):
            if event.content and event.content.parts:
                for part in event.content.parts:
                    if part.text:
                        chunks.append(part.text)

    return "\n".join(chunks).strip()


def main() -> None:
    """CLI entrypoint (`uv run orderguard --prompt '...'`)."""
    parser = argparse.ArgumentParser(
        description="Run OrderGuard synthetic multi-agent support operations CLI."
    )
    parser.add_argument("--prompt", required=True, help="Customer support message to process.")
    parser.add_argument("--user-id", default="demo-customer-01", help="Synthetic user ID.")
    parser.add_argument(
        "--session-id",
        default=f"sess-{uuid.uuid4().hex[:8]}",
        help="Persistent session ID for multi-turn state continuity.",
    )
    args = parser.parse_args()

    output = asyncio.run(
        run_interactive_turn(args.prompt, user_id=args.user_id, session_id=args.session_id)
    )
    print(output)


if __name__ == "__main__":
    main()
