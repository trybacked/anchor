"""The bench from the command line. ``anchor-bench <command> --help`` explains each one."""

from __future__ import annotations

import argparse
import logging
import os
import sys
import tarfile
import tempfile
from collections.abc import Sequence
from pathlib import Path

from anchor_engine import EngineError, ModelSettings

from . import growth, load, rebuild, report
from .analysis import Run, compare_arms, reading, tally
from .arms import ARMS
from .bench import HOME, Bench
from .check import check
from .embedding import LocalEmbedder
from .organizations import GROUP, ROUNDS, group_documents, load_all
from .provider import Provider
from .report import EVIDENCE
from .runner import Budget, work_all
from .scoring import Grader, read, save, score
from .seats import Journal, Room, SeatBook, serve
from .sessions import Library, plan, seat
from .tools import ONTOLOGIES, passages

RESULTS = EVIDENCE.parent / "RESULTS.md"
_EVIDENCE = {"first": "first", "first-group": "first", "second": "second", "third": "third"}


def _report(args: argparse.Namespace) -> int:
    text = report.results()
    if args.check:
        same = RESULTS.read_text(encoding="utf-8") == text
        print("RESULTS.md is up to date" if same else "RESULTS.md differs from the evidence")
        return 0 if same else 1
    RESULTS.write_text(text, encoding="utf-8")
    print(f"written: {RESULTS}")
    return 0


def _check(args: argparse.Namespace) -> int:
    found = 0
    with Bench(args.directory) as bench:
        for name in ROUNDS:
            for organization in load_all(name):
                problems = check(organization, bench.admin)
                found += len(problems)
                print(f"{name:7}{organization.id:16}{'fit' if not problems else ''}")
                print("".join(f"  - {problem}\n" for problem in problems), end="")
    return 1 if found else 0


def _grader(bench: Bench, round: str) -> Grader:
    organizations = {o.id: o for o in load_all(next(r for r in ROUNDS if r == round))}
    return Grader(organizations, bench.database)


def _score(args: argparse.Namespace) -> int:
    different = 0
    with Bench(args.directory) as bench, tempfile.TemporaryDirectory() as scratch:
        for name, round in _EVIDENCE.items():
            folder = Path(scratch) / name
            with tarfile.open(EVIDENCE / name / "calls.tar.xz") as archive:
                archive.extractall(folder, filter="data")
            scored, _ = score(folder, _grader(bench, round))
            stored, _ = read(EVIDENCE / name / "verdicts.json.gz")
            verdicts = {(s.seat, s.organization, s.question): s.outcome for s in stored}
            changed = [
                s for s in scored if verdicts[s.seat, s.organization, s.question] != s.outcome
            ]
            different += len(changed)
            print(f"{name:12}{len(scored):5} answers graded again, {len(changed)} differ")
    return 1 if different else 0


def _rebuild(args: argparse.Namespace) -> int:
    names = args.names or sorted(p.name.split(".")[0] for p in ONTOLOGIES.glob("*.replies.json.gz"))
    failed = 0
    with Bench(args.directory) as bench:
        for name in names:
            result = rebuild.rebuild(bench, name)
            path = ONTOLOGIES / f"{name}.yaml.gz"
            same = path.exists() and rebuild.same(result, name)
            if args.save:
                rebuild.save(result, name)
            failed += not same and not args.save
            counts = f"{len(result.ontology.metrics)} metrics, {len(result.ontology.rules)} rules"
            print(f"{name:16}{result.usage.requests:4} requests, {counts}: ", end="")
            print("the same ontology" if same else "saved" if args.save else "a different ontology")
    return 1 if failed else 0


def _grow(args: argparse.Namespace) -> int:
    raw = rebuild.stored(GROUP)
    base = passages(raw, group_documents())
    embedder = LocalEmbedder()
    organizations = [o for name in ROUNDS for o in load_all(name)]
    for copies in args.copies:
        ontology, pages = growth.grow(raw, base, copies)
        index = growth.index_of(ontology, pages, embedder)
        print(growth.measure(index, organizations, embedder), flush=True)
    return 0


def _load(args: argparse.Namespace) -> int:
    url, key = os.environ.get("ANCHOR_BASE_URL"), os.environ.get("ANCHOR_API_KEY")
    if not url or not key:
        print("Set ANCHOR_BASE_URL and ANCHOR_API_KEY.", file=sys.stderr)
        return 2
    questions = args.question or [
        f"({o.name}) {q.text}" for name in ROUNDS for o in load_all(name) for q in o.questions
    ]
    for agents in args.agents:
        print(load.run(url, key, questions, agents, args.seconds), flush=True)
    return 0


def _must_be_new(run: Path) -> None:
    if run.exists() and any(run.iterdir()):
        raise ValueError(f"{run} is not empty. Give every run a directory of its own.")


def _open(args: argparse.Namespace, library: Library, port: int) -> list[tuple[str, Path]]:
    """Prepare the seats of a new run. Returns their tokens and directories."""
    opened = []
    for session in plan(args.round, args.size, args.companies):
        for arm in args.arms:
            placed = seat(args.run / "desks", args.run, library, session, arm, args.model, port)
            opened.append((placed.token, args.run / "desks" / placed.token))
            print(f"{placed.token}  {session.where:14}{arm:9}{len(session.questions)} questions")
    return opened


def _finish(bench: Bench, args: argparse.Namespace) -> None:
    scored, efforts = score(args.run, _grader(bench, args.round))
    save(args.run / "verdicts.json", scored, efforts)
    run = Run(scored, efforts)
    print("\n" + report.accuracy(run.answers))
    others = [arm for arm in args.arms if arm != "anchor"]
    if "anchor" in args.arms and others:
        print("\n" + report.comparisons(compare_arms(run.answers, "anchor", others)))
    print("\n" + report.costs(reading(run.sessions)))
    print(f"\n{args.run / 'verdicts.json'}: {tally(run.answers).total} answers")


def _room(args: argparse.Namespace, library: Library) -> Room:
    return Room(SeatBook(args.run / "seats"), library, Journal(args.run / "journal"))


def _seats(args: argparse.Namespace) -> int:
    _must_be_new(args.run)
    with Bench(args.directory) as bench, Provider() as provider:
        library = Library(bench, provider, workspace=args.workspace)
        server = serve(_room(args, library), 0)
        _open(args, library, server.server_port)
        print(f"\nEach agent works in its own directory below {args.run / 'desks'}. Tell it:")
        print("  Read TASK.md and do what it says. Use only ./tool.")
        print("Press Ctrl+C when all of them are done: the answers are then graded.", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            print()
        _finish(bench, args)
    return 0


def _run(args: argparse.Namespace) -> int:
    env = {**os.environ, "ANCHOR_LLM_MODEL": args.model}
    if args.provider:
        env["ANCHOR_LLM_PROVIDER"] = args.provider
    _must_be_new(args.run)
    chat = ModelSettings.from_env(env).build().chat
    assert chat is not None, "a model was named"
    budget = Budget(args.max_tokens)
    with Bench(args.directory) as bench, Provider() as provider:
        library = Library(bench, provider, workspace=args.workspace)
        opened = _open(args, library, 0)
        book = SeatBook(args.run / "seats")
        seats = [
            (found, (path / "TASK.md").read_text(encoding="utf-8"))
            for token, path in opened
            if (found := book.find(token)) is not None
        ]
        ended = work_all(seats, _room(args, library), chat, budget, parallel=args.parallel)
        for token, reason in ended.items():
            print(f"{token}  {reason}")
        print(f"tokens used: {budget.used:,} of {args.max_tokens:,}")
        _finish(bench, args)
    return 0


def _arms(value: str) -> list[str]:
    chosen = [part.strip() for part in value.split(",")]
    if unknown := set(chosen) - set(ARMS):
        raise argparse.ArgumentTypeError(f"unknown: {', '.join(sorted(unknown))}")
    return chosen


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="anchor-bench", description=__doc__)
    parser.add_argument("--directory", type=Path, default=HOME, help="Where databases are kept")
    commands = parser.add_subparsers(required=True, metavar="command")

    def add(name: str, action: object, text: str) -> argparse.ArgumentParser:
        command = commands.add_parser(name, help=text, description=text)
        command.set_defaults(action=action)
        return command

    add("report", _report, "Write RESULTS.md from the evidence.").add_argument(
        "--check", action="store_true", help="Only say whether it is up to date"
    )
    add(
        "score", _score, "Grade every recorded answer again and compare with the published verdict."
    )
    add("check", _check, "Check questions and reference answers of every company.")
    again = add(
        "rebuild", _rebuild, "Build the ontologies again from recorded replies, without a key."
    )
    again.add_argument("names", nargs="*", help="Companies, or group. Default: all")
    again.add_argument("--save", action="store_true", help="Replace the stored ontologies")
    grow = add("grow", _grow, "Measure look-ups while the organization grows.")
    grow.add_argument("copies", nargs="*", type=int, default=[0, 4, 24])
    loaded = add("load", _load, "Measure a running Anchor server with many agents at once.")
    loaded.add_argument("--agents", type=int, nargs="+", default=[1, 4, 16, 64, 128])
    loaded.add_argument("--seconds", type=float, default=8.0)
    loaded.add_argument("--question", action="append", help="Ask this instead. Can be repeated")

    seats = add("seats", _seats, "Open seats for agents of your own: Claude Code, Codex, Cursor.")
    api = add("run", _run, "Let a model work through its API, with your key. This costs money.")
    for command in (seats, api):
        command.add_argument("run", type=Path, help="A new directory for this run")
        command.add_argument("--round", choices=ROUNDS, default="third")
        command.add_argument("--size", choices=("small", "large"), default="small")
        command.add_argument("--companies", nargs="+", default=[], help="Default: all of the round")
        command.add_argument(
            "--arms", type=_arms, default=["context", "anchor"], help=", ".join(ARMS)
        )
        command.add_argument(
            "--workspace",
            action="store_true",
            help="Read the Anchor workspace in ANCHOR_BASE_URL instead of the stored ontologies",
        )
    seats.add_argument("--model", default="agent", help="A name for the agents of this run")
    api.add_argument("--model", required=True, help="Chat model id")
    api.add_argument("--provider", choices=("openai", "anthropic", "openai-compatible"))
    api.add_argument("--max-tokens", type=int, default=2_000_000, help="Stop after so many tokens")
    api.add_argument("--parallel", type=int, default=2, help="Agents at the same time")
    return parser


def main(arguments: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(arguments)
    # Some libraries report every request and every stored memory.
    logging.disable(logging.INFO)
    try:
        return int(args.action(args))
    except (EngineError, ValueError, RuntimeError) as error:
        print(f"anchor-bench: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
