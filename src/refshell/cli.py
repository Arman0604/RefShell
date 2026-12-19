"""RefShell command registration and process exit handling."""

import sys
from contextvars import ContextVar
from importlib.metadata import version
from pathlib import Path
from typing import Annotated

import click
import typer

from refshell.console import Output
from refshell.core import enrichment, locations, operations, relations
from refshell.core.config import ConfigError, load_settings
from refshell.core.models import CommandResult, RefError
from refshell.core.organization import Organization
from refshell.core.references import PartialResult, References
from refshell.core.selectors import Selector
from refshell.diagnostics import diagnose
from refshell.execution import plans, runner

app = typer.Typer(
    add_completion=False,
    pretty_exceptions_enable=False,
    rich_markup_mode=None,
    context_settings={"help_option_names": []},
)
Help = Annotated[bool, typer.Option("--help", "-h", help="Show help and exit.")]
_arguments: ContextVar[list[str] | None] = ContextVar("arguments", default=None)


def invoke(args: list[str], output: Output, command: click.Command) -> int:
    """Dispatch an already tokenized command without replacing process argv."""
    token = _arguments.set(args)
    try:
        result = command.main(args=args.copy(), prog_name="ref", standalone_mode=False, obj=output)
        return result if isinstance(result, int) else 0
    finally:
        _arguments.reset(token)


@app.callback(invoke_without_command=True)
def root(
    ctx: typer.Context,
    json_mode: Annotated[bool, typer.Option("--json", help="Emit one JSON response.")] = False,
    debug: Annotated[bool, typer.Option("--debug", help="Include safe error details.")] = False,
    show_version: Annotated[bool, typer.Option("--version", help="Show the version.")] = False,
    help_: Help = False,
) -> None:
    """RefShell manages development resources locally."""
    output = ctx.obj if isinstance(ctx.obj, Output) else Output(json_mode, debug)
    ctx.obj = output
    if show_version:
        output.message("version", version("refshell"))
        ctx.exit()
    if help_ or ctx.invoked_subcommand is None:
        if output.json_mode:
            output.message("help", ctx.get_help())
        else:
            from refshell.interactive.help import print_help

            print_help(output.plain)
        ctx.exit()


@app.command()
def doctor(ctx: typer.Context, help_: Help = False) -> None:
    """Check local settings, tools and optional packages."""
    output: Output = ctx.obj
    if help_:
        output.message("help", ctx.get_help())
        return
    settings = load_settings()
    output.report(diagnose(settings), plain=settings.preferences.plain)


def _help(ctx: typer.Context, value: bool) -> None:
    if value and not ctx.resilient_parsing:
        ctx.obj.message("help", ctx.get_help())
        ctx.exit()


CommandHelp = Annotated[
    bool, typer.Option("--help", "-h", callback=_help, is_eager=True, help="Show help and exit.")
]
Replace = Annotated[bool, typer.Option("--replace", help="Reassign an existing name.")]
Region = Annotated[str | None, typer.Option("--region", help="AWS region, e.g. ap-south-1.")]


def service(ctx: typer.Context) -> References:
    settings = load_settings()
    ctx.obj.plain = settings.preferences.plain
    ctx.obj.command_name = ctx.info_name or ""
    ctx.obj.subject = ctx.params.get("reference") or ""
    if ctx.info_name == "find":
        ctx.obj.subject = "#" + ctx.params["tag"].removeprefix("#")
    return References(settings)


@app.command()
def ask(
    ctx: typer.Context,
    request: Annotated[str, typer.Argument(help="A request or keywords.")],
    dry_run: Annotated[
        bool, typer.Option("--dry-run", help="Preview without running operations.")
    ] = False,
    provider: Annotated[str | None, typer.Option(envvar="REFSHELL_AI_PROVIDER")] = None,
    model: Annotated[str | None, typer.Option()] = None,
    help_: CommandHelp = False,
) -> int:
    """Interpret a request using the same restricted catalog as ref shell."""
    from refshell.adapters import filesystem as fs
    from refshell.interactive.intent import ask as interpret
    from refshell.interactive.session import State

    current = getattr(ctx.obj, "state", None)
    state = current if isinstance(current, State) else State(fs.local(fs.cwd()))
    previous = state.provider, state.model
    state.provider = provider or state.provider
    state.model = model or state.model
    token = fs.session_directory.set(Path(state.cwd.path))
    try:
        return interpret(request, state, service(ctx), ctx.obj, dry_run)
    finally:
        fs.session_directory.reset(token)
        state.provider, state.model = previous


@app.command()
def shell(
    ctx: typer.Context,
    history: Annotated[
        str, typer.Option(help="Use memory, local or off for filtered history.")
    ] = "memory",
    provider: Annotated[str | None, typer.Option(envvar="REFSHELL_AI_PROVIDER")] = None,
    model: Annotated[str | None, typer.Option()] = None,
    help_: CommandHelp = False,
) -> None:
    """Start ref> for direct commands, plain native argv and English. No pipes or redirection."""
    if not ctx.obj.interactive():
        raise RefError(
            "terminal_required",
            "Use ref shell in a terminal without --json. Try ref ask or ref run -- PROGRAM.",
        )
    from refshell.interactive.session import session

    if history not in {"memory", "local", "off"}:
        raise RefError("invalid_history", "Choose memory, local or off for --history.")
    refs = service(ctx)
    session(refs, provider, model, history, plain=ctx.obj.plain)


@app.command()
def timeline(
    ctx: typer.Context,
    target: Annotated[str, typer.Argument(help="Folder, file or saved reference.")] = ".",
    last: Annotated[str | None, typer.Option(help="Look back 30m, 2h or 1d (default 1d).")] = None,
    since: Annotated[str | None, typer.Option(help="ISO start with timezone.")] = None,
    until: Annotated[str | None, typer.Option(help="ISO end with timezone (default now).")] = None,
    diff: Annotated[
        bool, typer.Option("--diff", help="Show available tracked text changes.")
    ] = False,
    include_all: Annotated[
        bool, typer.Option("--all", help="Include recorded commands and runtime observations.")
    ] = False,
    container: Annotated[
        str | None,
        typer.Option("--container", help="Read events for one pinned container with --all."),
    ] = None,
    ai_summary: Annotated[
        bool, typer.Option("--ai", help="Review available sources including --all.")
    ] = False,
    question: Annotated[str | None, typer.Option(help="Focus the timeline review locally.")] = None,
    provider: Annotated[
        str, typer.Option(envvar="REFSHELL_AI_PROVIDER", help="openai or groq.")
    ] = "openai",
    model: Annotated[str | None, typer.Option(help="Provider model identifier.")] = None,
    preview: Annotated[
        bool, typer.Option("--preview", help="Review the AI payload offline.")
    ] = False,
    save: Annotated[str | None, typer.Option(help="Save dated events as a collection.")] = None,
    replace: Replace = False,
    help_: CommandHelp = False,
) -> None:
    """Show recorded events by time and list current changes separately."""
    from refshell.timeline.events import Timeline
    from refshell.timeline.service import query

    if not ai_summary and (preview or question is not None or model is not None):
        raise RefError("timeline_ai", "Use --ai with --question, --preview or --model.")
    store = service(ctx).store

    def analyze(report: Timeline) -> dict[str, object]:
        from refshell.ai.timeline import analyze as review

        return review(
            store,
            report,
            provider=provider,
            model=model,
            question=question,
            preview=preview,
            approve=ctx.obj.approve_ai,
            prompt_key=ctx.obj.prompt_groq_key,
        )

    ctx.obj.timeline(
        query(
            store,
            target,
            last=last,
            since=since,
            until=until,
            diff=diff,
            include_all=include_all or ai_summary,
            container=container,
            analyzer=analyze if ai_summary else None,
            save=save,
            replace=replace,
        )
    )


@app.command()
def track(
    ctx: typer.Context,
    target: Annotated[str, typer.Argument(help="Project folder or alias.")] = ".",
    content: Annotated[
        bool, typer.Option("--content", help="Consent to local text snapshots.")
    ] = False,
    metadata_only: Annotated[
        bool, typer.Option("--metadata-only", help="Store paths and metadata only.")
    ] = False,
    ignore: Annotated[
        list[str] | None, typer.Option(help="Exclude a relative glob. Repeat as needed.")
    ] = None,
    max_files: Annotated[int, typer.Option(min=1, max=5000)] = 5000,
    max_kib: Annotated[int, typer.Option(min=1, max=256)] = 256,
    max_mib: Annotated[int, typer.Option(min=1, max=100)] = 100,
    days: Annotated[int, typer.Option(min=1, max=30)] = 7,
    runtime: Annotated[
        bool, typer.Option("--runtime", help="Sample project processes and listening TCP ports.")
    ] = False,
    help_: CommandHelp = False,
) -> None:
    """Watch a project in the foreground until Ctrl-C."""
    from refshell.timeline import journal, watcher
    from refshell.timeline.inventory import Options

    store = service(ctx).store
    root = watcher.project(store, target)
    output: Output = ctx.obj
    if metadata_only and content:
        raise RefError("tracking_mode", "Choose one of --metadata-only or --content.")
    if not metadata_only and not content:
        if not output.interactive() or not typer.confirm(
            f"Save eligible text from {root.path} unencrypted locally for up to {days} days? "
            "Filters may miss secrets.",
            default=False,
        ):
            raise RefError(
                "tracking_consent", "Choose --metadata-only or explicitly allow --content.", 5
            )
        content = True
    options = Options(content, max_files, max_kib, max_mib, days, tuple(ignore or ()), runtime)
    session = journal.Session(store, root, options)

    def ready() -> None:
        if not output.json_mode:
            output.tracking(journal.inspect(store, root))
            print("Tracking in this terminal. Press Ctrl-C to stop.", flush=True)

    watcher.watch(session, ready)
    output.tracking(journal.inspect(store, root))


privacy = typer.Typer(help="Review and clear local tracker history.", rich_markup_mode=None)
app.add_typer(privacy, name="privacy")


@privacy.callback(invoke_without_command=True)
def privacy_commands(ctx: typer.Context, help_: CommandHelp = False) -> None:
    if ctx.invoked_subcommand is None:
        ctx.obj.message("help", ctx.get_help())


@privacy.command("inspect")
@app.command("track-status")
def track_status(
    ctx: typer.Context,
    target: Annotated[str, typer.Argument(help="Project folder or alias.")] = ".",
    help_: CommandHelp = False,
) -> None:
    """Show recent tracker coverage, skipped files and stored text size."""
    from refshell.timeline import journal, watcher

    store = service(ctx).store
    ctx.obj.tracking(journal.inspect(store, watcher.project(store, target)))


@privacy.command("purge")
def privacy_purge(
    ctx: typer.Context,
    target: Annotated[str, typer.Argument(help="Project folder or alias.")] = ".",
    confirm: Annotated[str | None, typer.Option(help="Token from this project's preview.")] = None,
    help_: CommandHelp = False,
) -> None:
    """Preview removal of tracker history for one project. Confirm to apply."""
    from refshell.timeline import journal, watcher

    store = service(ctx).store
    ctx.obj.tracking(
        journal.inspect(store, watcher.project(store, target), purge=True, confirm=confirm)
    )


@app.command()
def pin(
    ctx: typer.Context,
    target: str,
    name: Annotated[str | None, typer.Option("--as", help="Name for this reference.")] = None,
    region: Region = None,
    replace: Replace = False,
    help_: CommandHelp = False,
) -> None:
    """Save a local, Git, Docker, Kubernetes or AWS resource.

    Use k8s:pod:NAMESPACE/NAME, aws:ec2:ID, aws:rds:NAME or aws:s3:BUCKET.
    """
    ctx.obj.pinned(service(ctx).pin(target, name, replace, region), name)


@app.command("list")
def list_refs(
    ctx: typer.Context,
    limit: Annotated[int, typer.Option(min=1, max=1000)] = 100,
    offset: Annotated[int, typer.Option(min=0, max=2147483647)] = 0,
    help_: CommandHelp = False,
) -> None:
    """List saved resources and all their aliases."""
    ctx.obj.rows(service(ctx).listing(limit, offset), offset=offset)


@app.command()
def show(ctx: typer.Context, reference: str, help_: CommandHelp = False) -> None:
    """Show a reference or one public property."""
    ctx.obj.resource(
        service(ctx).show(reference), stream=reference.endswith((".stdout", ".stderr"))
    )


@app.command()
def inspect(ctx: typer.Context, reference: str, help_: CommandHelp = False) -> None:
    """Inspect a reference, a collection or a live #tag selection."""
    ctx.obj.resource(
        service(ctx).show(reference, inspect=True),
        stream=reference.endswith((".stdout", ".stderr")),
    )


@app.command()
def forget(ctx: typer.Context, reference: str, help_: CommandHelp = False) -> None:
    """Remove one alias while leaving the target untouched."""
    service(ctx).forget(reference)
    ctx.obj.message("forgotten", reference)


@app.command()
def ls(
    ctx: typer.Context,
    path: Annotated[str, typer.Argument(help="Directory path or reference.")] = ".",
    save: Annotated[str | None, typer.Option("--save", help="Save ordered membership.")] = None,
    replace: Replace = False,
    help_: CommandHelp = False,
) -> None:
    """List direct children of a local directory, excluding links."""
    collection, items = service(ctx).ls(path, save, replace)
    ctx.obj.rows(items, collection)


@app.command("open")
def open_ref(
    ctx: typer.Context,
    reference: str,
    line: Annotated[int | None, typer.Option(min=1, max=2147483647)] = None,
    column: Annotated[int | None, typer.Option(min=1, max=2147483647)] = None,
    help_: CommandHelp = False,
) -> None:
    """Open a file, directory, URL, or a set of resolved file locations."""
    ctx.obj.resource(service(ctx).open(reference, line, column, ctx.obj.confirm_files))


@app.command()
def resolve(
    ctx: typer.Context,
    reference: str,
    kind: Annotated[str, typer.Option("--type", help="Resolve file locations.")] = "file",
    save: Annotated[str | None, typer.Option(help="Save verified locations.")] = None,
    replace: Replace = False,
    help_: CommandHelp = False,
) -> None:
    """Find file locations in a captured command's diagnostics."""
    refs = service(ctx)
    item = refs.target(reference)
    if kind != "file" or not isinstance(item, CommandResult):
        raise RefError("expected_capture", "Use resolve @result --type file.")
    report, _ = locations.resolve(refs, item, ctx.obj.confirm_files, save, replace)
    if report["unresolved"]:
        raise PartialResult(report, "Some locations could not be resolved.")
    ctx.obj.resource(report)


@app.command()
def run(
    ctx: typer.Context,
    argv: Annotated[list[str], typer.Argument(help="Use -- PROGRAM [ARGS...].")],
    timeout: Annotated[int, typer.Option(min=1, max=86400)] = 60,
    help_: CommandHelp = False,
) -> int:
    """Run an explicit command. Use @@ to pass a literal leading @."""
    raw = _arguments.get() or sys.argv[1:]
    if "--" not in raw or raw[raw.index("--") + 1 :] != argv:
        raise RefError("missing_boundary", "Use ref run -- PROGRAM [ARGS...].")
    result = operations.run(service(ctx), argv, timeout)
    ctx.obj.child(result)
    return result.exit_code


def organization(ctx: typer.Context) -> Organization:
    return Organization(service(ctx).store)


@app.command()
def select(
    ctx: typer.Context,
    kind: Annotated[
        str | None,
        typer.Option("--type", help="Live types include ec2, rds, s3, pod, container and image."),
    ] = None,
    name: Annotated[str, typer.Option(help="Case-insensitive name or alias pattern.")] = "*",
    region: Region = None,
    namespace: Annotated[
        str | None, typer.Option(help="Kubernetes namespace for --type pod (current by default).")
    ] = None,
    capability: Annotated[str | None, typer.Option(help="Filter by supported operation.")] = None,
    source: Annotated[
        str | None, typer.Option("--from", help="Collection or #tag to filter.")
    ] = None,
    save: Annotated[str | None, typer.Option(help="Save an ordered snapshot.")] = None,
    replace: Replace = False,
    help_: CommandHelp = False,
) -> None:
    """Select live or stored resources by type, name or capability."""
    selector = Selector.build(kind, name, capability)
    ctx.obj.resource(
        organization(ctx).select(selector, source, save, replace, namespace, region),
        selection=selector.kinds[0] if len(selector.kinds) == 1 else None,
    )


group = typer.Typer(help="Create groups from saved collections and tags.", rich_markup_mode=None)
meta = typer.Typer(help="Manage custom text fields.", rich_markup_mode=None)
app.add_typer(group, name="group")
app.add_typer(meta, name="meta")


@group.callback(invoke_without_command=True)
@meta.callback(invoke_without_command=True)
def subgroup(ctx: typer.Context, help_: CommandHelp = False) -> None:
    if ctx.invoked_subcommand is None:
        ctx.obj.message("help", ctx.get_help())


@group.command("create")
def group_create(
    ctx: typer.Context,
    name: str,
    sources: Annotated[
        list[str], typer.Option("--from", help="Collection or #tag. Repeat for a union.")
    ],
    replace: Replace = False,
    help_: CommandHelp = False,
) -> None:
    """Copy ordered, unique member identities into a new group."""
    ctx.obj.resource(organization(ctx).group(name, sources, replace))


Members = Annotated[bool, typer.Option("--members", help="Apply to all members with confirmation.")]


@app.command()
def tag(
    ctx: typer.Context,
    reference: str,
    label: Annotated[str | None, typer.Argument(help="One tag to add.")] = None,
    tags: Annotated[
        str | None,
        typer.Option("--tag", help="Comma-separated tags. Prefix a tag with - to remove it."),
    ] = None,
    members: Members = False,
    help_: CommandHelp = False,
) -> None:
    """Add searchable tags or remove them with --tag -NAME."""
    if (label is None) == (tags is None):
        raise RefError("invalid_arguments", "Supply a tag or use --tag NAME,NAME.")
    remove = False
    values: str | list[str]
    if tags is not None:
        values = [part.strip() for part in tags.split(",")]
        remove = values[0].startswith("-")
        if any(part.startswith("-") != remove for part in values):
            raise RefError("invalid_tag", "Add and remove tags in separate commands.")
        if remove:
            values = [part[1:] for part in values]
    else:
        assert label is not None
        values = label
    ctx.obj.tagged(
        organization(ctx).tag(
            reference, values, remove=remove, members=members, confirm=ctx.obj.confirm_tags
        )
    )


@app.command()
def untag(
    ctx: typer.Context,
    reference: str,
    label: str,
    members: Members = False,
    help_: CommandHelp = False,
) -> None:
    """Remove a tag from a resource."""
    ctx.obj.tagged(
        organization(ctx).tag(
            reference, label, remove=True, members=members, confirm=ctx.obj.confirm_tags
        )
    )


@app.command()
def find(
    ctx: typer.Context, tag: Annotated[str, typer.Option("--tag")], help_: CommandHelp = False
) -> None:
    """Find resources carrying a tag."""
    ctx.obj.resource(organization(ctx).find(tag))


@app.command()
def note(ctx: typer.Context, reference: str, text: str, help_: CommandHelp = False) -> None:
    """Save a note. Pass an empty string to clear it."""
    ctx.obj.resource(organization(ctx).note(reference, text))


@meta.command("set")
def meta_set(
    ctx: typer.Context, reference: str, key: str, value: str, help_: CommandHelp = False
) -> None:
    """Set a custom text field."""
    ctx.obj.resource(organization(ctx).meta(reference, key, value=value))


@meta.command("get")
def meta_get(ctx: typer.Context, reference: str, key: str, help_: CommandHelp = False) -> None:
    """Read one custom field."""
    ctx.obj.resource(organization(ctx).meta(reference, key))


@meta.command("unset")
def meta_unset(ctx: typer.Context, reference: str, key: str, help_: CommandHelp = False) -> None:
    """Remove one custom field."""
    ctx.obj.resource(organization(ctx).meta(reference, key, unset=True))


graph = typer.Typer(help="Discover and query an offline project graph.", rich_markup_mode=None)
app.add_typer(graph, name="graph")
ai = typer.Typer(help="Discover inferred relationships and check impact.", rich_markup_mode=None)
app.add_typer(ai, name="ai")
Project = Annotated[Path, typer.Option("--project", help="Project directory.")]
Depth = Annotated[int, typer.Option("--depth", min=1, max=512, help="Maximum hops (1 for direct).")]


@ai.callback(invoke_without_command=True)
@graph.callback(invoke_without_command=True)
def graph_commands(ctx: typer.Context, help_: CommandHelp = False) -> None:
    if ctx.invoked_subcommand is None:
        ctx.obj.message("help", ctx.get_help())


@ai.command("discover")
def ai_discover(
    ctx: typer.Context,
    project: Project = Path("."),
    provider: Annotated[
        str, typer.Option("--provider", envvar="REFSHELL_AI_PROVIDER", help="openai or groq.")
    ] = "openai",
    model: Annotated[str | None, typer.Option(help="Model ID for the selected provider.")] = None,
    preview: Annotated[
        bool, typer.Option("--preview", help="Review eligible data offline.")
    ] = False,
    refresh: Annotated[
        bool, typer.Option("--refresh", help="Replace the local graph snapshot.")
    ] = False,
    no_runtime: Annotated[
        bool, typer.Option("--no-runtime", help="Exclude runtime observations.")
    ] = False,
    confirm: Annotated[
        bool, typer.Option("--confirm", help="Review each inference for confirmation.")
    ] = False,
    help_: CommandHelp = False,
) -> None:
    """Find possible relationships with explicit, one-run cloud approval."""
    from refshell.ai.discovery import discover

    output: Output = ctx.obj
    output.analysis(
        discover(
            service(ctx).store,
            project,
            provider=provider,
            prompt_key=output.prompt_groq_key,
            model=model,
            preview=preview,
            refresh=refresh,
            runtime=not no_runtime,
            confirm=confirm,
            approve=output.approve_ai,
        )
    )


@ai.command("impact")
def ai_impact(
    ctx: typer.Context,
    command: str,
    project: Project = Path("."),
    refresh: Annotated[
        bool, typer.Option("--refresh", help="Rescan project evidence first.")
    ] = False,
    help_: CommandHelp = False,
) -> None:
    """Explain likely effects of 'docker [compose] stop|restart NAME' offline."""
    from refshell.ai.impact import impact

    ctx.obj.analysis(impact(service(ctx).store, project, command, refresh=refresh))


@graph.command("discover")
def graph_discover(
    ctx: typer.Context,
    project: Project = Path("."),
    aws: Annotated[
        list[str] | None,
        typer.Option("--aws", help="Read a pinned AWS resource or collection. Repeatable."),
    ] = None,
    pod: Annotated[
        list[str] | None,
        typer.Option("--pod", help="Read a pinned Kubernetes pod or collection. Repeatable."),
    ] = None,
    no_runtime: Annotated[
        bool, typer.Option("--no-runtime", help="Skip process and Docker checks.")
    ] = False,
    help_: CommandHelp = False,
) -> None:
    """Discover project relationships. Add --pod or --aws for explicit remote reads."""
    from refshell.graph.discovery import discover

    result = discover(service(ctx).store, project, runtime=not no_runtime, pods=pod, cloud=aws)
    ctx.obj.graph(result.view(), current=project == Path("."))


@graph.command("show")
def graph_show(
    ctx: typer.Context,
    project: Project = Path("."),
    history: Annotated[
        bool, typer.Option("--history", help="Include up to four prior snapshots.")
    ] = False,
    help_: CommandHelp = False,
) -> None:
    """Show saved evidence without probing external tools."""
    from refshell.graph import discovery, repository

    result = repository.load(service(ctx).store, discovery.project(project), history=history)
    ctx.obj.graph(result.view(), saved=True, current=project == Path("."))


def _connections(
    ctx: typer.Context, reference: str, project: Path, depth: int, reverse: bool
) -> None:
    from refshell.graph.queries import traverse

    data = traverse(service(ctx).store, project, reference, depth=depth, reverse=reverse)
    ctx.obj.graph(data)


@app.command()
def dependencies(
    ctx: typer.Context,
    reference: str,
    project: Project = Path("."),
    depth: Depth = 512,
    help_: CommandHelp = False,
) -> None:
    """Show supported dependency paths for @reference or service:NAME."""
    _connections(ctx, reference, project, depth, False)


@app.command()
def dependents(
    ctx: typer.Context,
    reference: str,
    project: Project = Path("."),
    depth: Depth = 512,
    help_: CommandHelp = False,
) -> None:
    """Show which resources depend on @reference or service:NAME."""
    _connections(ctx, reference, project, depth, True)


@app.command()
def follow(
    ctx: typer.Context,
    reference: str,
    relation: Annotated[
        str, typer.Option("--to", help="image, changed-files, repository, executable or owner")
    ],
    save: Annotated[str | None, typer.Option(help="Name the target or result collection.")] = None,
    replace: Replace = False,
    help_: CommandHelp = False,
) -> int:
    """Follow a verified relationship from a resource or collection."""
    try:
        result = relations.follow(service(ctx).store, reference, relation, save, replace)
    except PartialResult as exc:
        if ctx.obj.json_mode:
            raise
        ctx.obj.resource(exc.data, follow=(reference, save))
        ctx.obj.error(exc.code, str(exc), exc)
        return exc.status
    ctx.obj.resource(result, follow=(reference, save))
    return 0


@app.command(context_settings={"allow_extra_args": True})
def enrich(
    ctx: typer.Context,
    reference: str,
    fields: Annotated[
        str,
        typer.Option(
            "--with",
            help="git.status, git.lastCommit, docker.image, docker.status, docker.ports",
        ),
    ],
    help_: CommandHelp = False,
) -> int:
    """Refresh provider metadata while preserving aliases and membership."""
    for part in ctx.args:
        if not fields.rstrip().endswith(","):
            raise RefError("invalid_arguments", "Separate enrichment fields with commas.")
        fields += part
    try:
        result = enrichment.enrich(service(ctx).store, reference, fields)
    except PartialResult as exc:
        if ctx.obj.json_mode:
            raise
        ctx.obj.resource(exc.data, enriched=reference)
        ctx.obj.error(exc.code, str(exc), exc)
        return exc.status
    except RefError as exc:
        if ctx.obj.json_mode or ctx.obj.plain or not sys.stderr.isatty():
            raise
        ctx.obj.enrich_error(exc)
        return exc.status
    ctx.obj.resource(result, enriched=reference)
    return 0


plan_app = typer.Typer(help="Inspect saved MERGE plans.", rich_markup_mode=None)
app.add_typer(plan_app, name="plan")


@plan_app.callback(invoke_without_command=True)
def plan_commands(ctx: typer.Context, help_: CommandHelp = False) -> None:
    if ctx.invoked_subcommand is None:
        ctx.obj.message("help", ctx.get_help())


PlanDetails = Annotated[
    bool, typer.Option("--details", help="Show exact arguments, effects and evidence.")
]


@plan_app.command("show")
def plan_show(
    ctx: typer.Context, plan_id: str, details: PlanDetails = False, help_: CommandHelp = False
) -> None:
    """Inspect a saved plan and its execution status without applying it."""
    from refshell.execution import ledger

    ctx.obj.saved_plan(*ledger.load(service(ctx).store, plan_id), details=details)


@app.command("apply")
def apply_plan(ctx: typer.Context, plan_id: str, help_: CommandHelp = False) -> int:
    """Review and approve one exact, unexpired plan interactively."""
    from refshell.execution import ledger
    from refshell.execution.semantic import ProposalPlan

    output: Output = ctx.obj
    tasks: tuple[plans.CommandSpec, ...] = ()

    def approve(plan: ProposalPlan, expected: str) -> bool:
        nonlocal tasks
        tasks = tuple(step.task for step in plan.steps)
        return output.approve_plan(plan, expected)

    code, result = ledger.apply(
        service(ctx),
        plan_id,
        approve,
        None if output.json_mode else output.merge_stream,
    )
    output.merge_result(code, result, tasks)
    return code


@app.command()
def merge(
    ctx: typer.Context,
    commands: Annotated[
        list[str] | None, typer.Argument(help="Two or more quoted commands.")
    ] = None,
    commands_file: Annotated[
        Path | None, typer.Option(help="UTF-8 JSON array of argv arrays.")
    ] = None,
    ai_review: Annotated[bool, typer.Option("--ai", help="Preview a saved conflict plan.")] = False,
    details: PlanDetails = False,
    provider: Annotated[
        str | None,
        typer.Option(
            "--provider",
            envvar="REFSHELL_AI_PROVIDER",
            help="Opt into Groq or OpenAI review with --ai.",
        ),
    ] = None,
    model: Annotated[
        str | None, typer.Option("--model", help="Optional reviewer model ID.")
    ] = None,
    parallel: Annotated[
        bool, typer.Option("--parallel", help="Run independent tasks together (default).")
    ] = False,
    sequential: Annotated[
        bool, typer.Option("--sequential", help="Run in order until failure.")
    ] = False,
    dry_run: Annotated[
        bool, typer.Option("--dry-run", help="Preview effects and conflicts.")
    ] = False,
    cwd: Annotated[Path, typer.Option(help="Working directory for all tasks.")] = Path("."),
    timeout: Annotated[int, typer.Option(min=1, max=86400)] = 60,
    jobs: Annotated[int, typer.Option(min=1, max=plans.MAX_WORKERS)] = 4,
    save: Annotated[str | None, typer.Option(help="Name the merge result.")] = None,
    save_output: Annotated[
        bool, typer.Option("--save-output", help="Persist bounded task streams.")
    ] = False,
    replace: Replace = False,
    help_: CommandHelp = False,
) -> int:
    """Run independent commands with separate output and explicit effects."""
    if parallel and sequential:
        raise RefError("invalid_mode", "Choose --parallel or --sequential.")
    rows = plans.commands(commands or [], commands_file)
    refs = service(ctx)
    if ai_review:
        from refshell.ai import conflict
        from refshell.execution import ledger, semantic

        display: Output = ctx.obj
        proposal = semantic.build(
            refs,
            rows,
            "sequential" if sequential else "parallel",
            jobs,
            timeout,
            cwd,
            commands_file is not None,
            save,
            replace,
            save_output,
        )
        selected = provider or ("openai" if model else None)
        if selected and not proposal.blockers:
            if selected.lower() not in ("openai", "groq"):
                raise RefError("invalid_provider", "Choose --provider openai or --provider groq.")
            if display.interactive():
                proposal = conflict.review(
                    proposal, selected, model, display.prompt_groq_key, display.approve_ai
                )
            else:
                proposal = proposal.model_copy(
                    update={"review": "Local only. Cloud review requires an interactive terminal."}
                )
        ledger.save(refs.store, proposal)
        if dry_run or proposal.blockers or not display.interactive():
            display.saved_plan(
                *ledger.load(refs.store, proposal.digest), details=details, dry_run=dry_run
            )
            return 0
        return apply_plan(ctx, proposal.digest)
    if model or ctx.get_parameter_source("provider") == click.core.ParameterSource.COMMANDLINE:
        raise RefError("invalid_mode", "Use --provider or --model with --ai.")
    plan = plans.plan(
        refs,
        rows,
        "sequential" if sequential else "parallel",
        jobs,
        timeout,
        cwd,
        commands_file is not None,
        save,
        replace,
        save_output,
    )
    output: Output = ctx.obj
    if dry_run or plan.blocked:
        output.merge_plan(plan, details=details, dry_run=dry_run)
        return 5 if plan.blocked else 0
    code, result = runner.execute(
        refs, plan, output.confirm_merge, None if output.json_mode else output.merge_stream
    )
    output.merge_result(code, result, plan.tasks)
    return code


@app.command()
def capture(
    ctx: typer.Context,
    args: Annotated[
        list[str], typer.Argument(help="Optional @alias followed by -- PROGRAM [ARGS...].")
    ],
    timeout: Annotated[int, typer.Option(min=1, max=86400)] = 60,
    replace: Replace = False,
    open_errors: Annotated[
        bool, typer.Option("--open-errors", help="Open failed test locations.")
    ] = False,
    help_: CommandHelp = False,
) -> int:
    """Run an explicit command and save bounded output, including failures."""
    raw = _arguments.get() or sys.argv[1:]
    if "--" not in raw:
        raise RefError("missing_boundary", "Use ref capture [@name] -- PROGRAM [ARGS...].")
    argv = raw[raw.index("--") + 1 :]
    prefix = len(args) - len(argv)
    if not argv or prefix not in (0, 1) or args[prefix:] != argv:
        raise RefError("invalid_capture", "Use ref capture [@name] -- PROGRAM [ARGS...].")
    refs = service(ctx)
    output: Output = ctx.obj
    saved = operations.capture(
        refs,
        args[0] if prefix else None,
        argv,
        replace,
        timeout,
        None if output.json_mode else output.stream,
    )
    if (
        open_errors
        and saved.item.exit_code
        and not saved.item.timed_out
        and saved.item.operation == "capture"
    ):
        report: dict[str, object] = {}
        try:
            report, targets = locations.resolve(refs, saved.item, output.confirm_files)
            report.update(refs.open_locations(targets, output.confirm_files))
        except PartialResult as exc:
            report.update(exc.data)
        except RefError as exc:
            report.update(error=exc.code, message=str(exc))
        saved.data["resolution"] = report
    output.capture(saved)
    return saved.result.exit_code


@app.command()
def logs(
    ctx: typer.Context,
    reference: str,
    tail: Annotated[int, typer.Option(min=1, max=1000)] = 100,
    help_: CommandHelp = False,
) -> None:
    """Read a bounded tail from one verified local Docker container."""
    ctx.obj.child(operations.logs(service(ctx), reference, tail))


@app.command()
def restart(
    ctx: typer.Context,
    reference: str,
    dry_run: Annotated[bool, typer.Option("--dry-run")] = False,
    help_: CommandHelp = False,
) -> None:
    """Preview or confirm a restart of fixed local container IDs."""
    ctx.obj.resource(operations.restart(service(ctx), reference, dry_run, ctx.obj.confirm_restart))


def main() -> int:
    """Map parser and service errors to a single safe response."""
    args = sys.argv[1:]
    # The parser can fail before the root callback. Ignore passthrough arguments.
    options = args[: args.index("--")] if "--" in args else args
    output = Output("--json" in options, "--debug" in options)
    try:
        result = app(prog_name="ref", args=args, standalone_mode=False, obj=output)
        return result if isinstance(result, int) else 0
    except PartialResult as exc:
        output.partial(exc)
        return exc.status
    except RefError as exc:
        output.error(exc.code, str(exc), exc)
        return exc.status
    except click.UsageError as exc:
        output.error("invalid_arguments", "Invalid command or option. Run ref --help.", exc)
        return 2
    except ConfigError as exc:
        output.error("config_error", str(exc), exc)
        return 7
    except (KeyboardInterrupt, click.Abort) as exc:
        output.error("interrupted", "Interrupted.", exc)
        return 130
    except Exception as exc:
        output.error("internal_error", "Unexpected failure. Try ref --debug doctor.", exc)
        return 7
