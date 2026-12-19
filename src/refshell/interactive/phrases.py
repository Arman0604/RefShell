"""Local, typed slots shared by interactive requests and ref ask."""

import re

from refshell.interactive.catalog import Question, Response, Unsupported, single
from refshell.interactive.tools import Context

REF = r"@[a-z0-9][a-z0-9_-]*(?:\[\d+\])?"
NAME = r"[a-z][a-z0-9_-]*"
TAG = r"[a-z0-9][a-z0-9_-]*"
FOLDER = r"[a-z0-9_][\w.-]*"
GET = (
    r"(?:(?:show|list|display|give|read|view|fetch|get|check|find|tell|print|see)(?: "
    r"me)?|what(?: is| are)?|which|where is)"
)
KINDS = {
    "containers": "container",
    "images": "image",
    "pods": "pod",
    "ec2 instances": "ec2",
    "instances": "ec2",
    "rds databases": "rds",
    "rds instances": "rds",
    "buckets": "s3",
    "s3 buckets": "s3",
    "processes": "process",
    "endpoints": "endpoint",
    "files": "file",
    "folders": "directory",
    "directories": "directory",
    "urls": "url",
    "repositories": "git_repo",
    "commits": "git_commit",
    "command results": "command_result",
    "captures": "command_result",
    "executables": "executable",
    "collections": "collection",
}
PREFACE = re.compile(
    r"^(?:(?:hey|hi|please|kindly|just|now|quickly|go ahead and|i want you to|i need you to|"
    r"i (?:want|need|would like) to|you have to|(?:can|could|would|will) you|(?:can|may) i)[, ]+)+",
    re.I,
)


def core(text: str) -> str:
    body = PREFACE.sub("", text.strip(), count=1).strip()
    # Trailing words and punctuation can be literal user data.
    if re.match(
        r"^(?:(?:add|leave|write|save|attach) (?:a )?note|note|set|update|change)\b", body, re.I
    ):
        return body
    body = body.removesuffix("?").strip()
    if re.search(r"\b(?:as|called|named|to|with|label|tag|into) \S+$", body, re.I):
        return body
    return re.sub(r"(?:,?\s+)(?:please|for me|right now|now)[.!]?$", "", body, flags=re.I)


def session_phrase(text: str) -> str:
    """Translate complete session requests without passing prose to native execution."""
    body = core(text)
    for pattern, command in (
        (
            r"(?:help|(?:show|list)(?: me)? (?:all )?(?:available )?(?:commands|help)|what "
            r"can you do)",
            "help",
        ),
        (
            r"(?:where am i|pwd|(?:show|print|what is)(?: me)? (?:the |my )?(?:current |"
            r"working )+(?:folder|directory|path))",
            "pwd",
        ),
        (r"(?:clear(?: the)?(?: screen| terminal)?|clean the screen)", "clear"),
        (r"(?:exit|quit|leave|close)(?: the)?(?: refshell| shell)?", "exit"),
        (
            r"(?:clear|reset|forget)(?: the| my)? (?:session |conversation )?context",
            ":clear-context",
        ),
        (r"(?:clear|reset)(?: the| my)? (?:command |shell )history", ":clear-history"),
    ):
        if re.fullmatch(pattern, body, re.I):
            return command
    if m := re.fullmatch(
        r"(?:how (?:do|can) i use|help (?:me )?with|show help (?:for|on)) (?:ref "
        r")?([a-z-]+(?: [a-z-]+)?)",
        body,
        re.I,
    ):
        return "help " + m[1].lower()
    if m := re.fullmatch(
        r"(?:go|move|switch|change(?: directory| folders?)?) (?:to|into) (.+)", body, re.I
    ):
        return "cd " + m[1]
    return text


def parse(text: str, ctx: Context) -> Response | None:
    body = core(text)
    if not body:
        return None
    if re.search(r"\b(?:never|don't|dont|do not|cannot|shouldn't|must not)\b", body, re.I):
        if "inspect" in body.lower():
            return Question(message="No action taken. Specify one affirmative request.")
        return Unsupported(message="Could not identify one affirmative request.")
    if re.search(r"[|;&\x60<>]|\$\(", body) and "https://" not in body:
        return None
    body = re.sub(r"""(['"])(@[\w-]+(?:\[\d+\])?)\1""", r"\2", body, count=1)

    def match(pattern: str) -> re.Match[str] | None:
        return re.fullmatch(pattern, body, flags=re.I)

    if m := match(
        rf"(?:open|launch) (?:the |my )?(?:file |folder |reference |editor for )?({REF})"
    ):
        return single("open", target=m[1])
    if m := match(
        r"(?:save|pin|keep|store) (?:the |my )?(?:current |working |this )+(?:folder|"
        rf"directory|project) (?:as|under|named|called) @?({NAME})"
    ):
        return single("pin", value=".", name=m[1])
    if m := match(rf"(?:add|assign|attach) (?:the )?(?:tag|label) #?({TAG}) (?:to|on) ({REF})"):
        return single("tag", target=m[2], value=m[1])
    if m := match(
        rf"(?:set|update) (?:metadata )?(?:on |for )?({REF}) (?:field )?({NAME}) (?:to|as) (.+)"
    ):
        return single("meta_set", target=m[1], value=m[2], name=m[3].strip('"'))
    if ("metadata " in body.lower() or "field " in body.lower()) and (
        m := match(rf"(?:show|get|read) (?:metadata )?({REF}) (?:field )?({NAME})")
    ):
        return single("meta_get", target=m[1], value=m[2])
    if m := match(
        r"(?:read|get|show|display) (?:me )?(?:the )?(?:history|timeline)(?: for| of)?(?: "
        rf"({REF}))?(?: (?:for )?(?:the )?(?:past|last) (.+))?"
    ):
        from refshell.interactive.language import duration

        period = duration(m[2].lower()) if m[2] else "1d"
        if not period:
            return Question(message="Choose an interval such as 30 minutes or 2 hours.")
        return single("timeline", target=m[1], value=period)
    if match(
        r"(?:help|what can you do|(?:list|show)(?: me)? (?:all )?(?:available )?commands|"
        r"how do i use refshell)"
    ):
        return single("help")
    if match(r"(?:what(?: is)?|show|check|print) (?:my |the )?(?:installed )?refshell version"):
        return single("version")
    if match(
        r"(?:(?:check|diagnose|verify|test) (?:my |the )?(?:refshell )?(?:installation|"
        r"setup|health|tools|environment)|run (?:the )?(?:doctor|diagnostics))"
    ):
        return single("doctor")
    if match(r"(?:start|launch|enter|open) (?:the )?(?:interactive )?(?:refshell|shell)"):
        return Question(
            message="Start ref shell in your terminal. At ref> you are already inside RefShell."
        )
    if match(
        r"(?:show|list|display|find)(?: me)? (?:all )?(?:of )?(?:my )?(?:saved |pinned "
        r")?(?:references|aliases|refs|bookmarks|pins)"
    ):
        return single("list")
    if m := match(
        rf"(?:make|create|add) (?:a )?(?:new )?(?:directory|folder) (?:named |called )?({FOLDER})"
    ):
        return single("mkdir", value=m[1])
    if m := match(
        r"(?:list|show|display)(?: me)? (?:all )?(?:the )?(?:files|contents|directory "
        r"contents)(?: (?:of |in |under )?(?:here|this (?:folder|directory)|(?:the "
        rf")?current (?:folder|directory)|({REF})))?(?: (?:and )?(?:save (?:them )?)?as "
        rf"@?({NAME}))?"
    ):
        return single("ls_save" if m[2] else "ls", target=m[1], name=m[2])
    if m := match(
        rf"{GET} (?:the )?(path|name|url|id|size|port|host|stdout|stderr|line|column|"
        rf"exit_code|pid|status|kind) (?:for|of|from|on) ({REF})"
    ):
        return single("show", target=m[2], value=m[1].lower())
    if m := match(
        r"(?:show|display|read|view)(?: me)? (?:the )?(?:stored |saved )?(?:reference |"
        rf"alias )?({REF})(?:\.([a-z_]+))?"
    ):
        return single("show", target=m[1], value=m[2])
    if m := match(rf"(?:find|show|list|search for) (?:the )?#({TAG})"):
        return single("find", value=m[1])
    if m := match(rf"forget (?:the |my )?(?:saved )?(?:alias |reference )?(@{NAME})"):
        return single("forget", target=m[1])
    if m := match(
        rf"(?:create|make|save) (?:a )?group (?:called |named )?@?({NAME}) (?:from|using|"
        rf"with) ({REF})"
    ):
        return single("group", target=m[2], name=m[1])
    if m := match(rf"(?:add|give) ({REF}) (?:the )?(?:tag|label) #?({TAG})"):
        return single("tag", target=m[1], value=m[2])
    if m := match(rf"untag ({REF}) (?:with |as )?#?({TAG})"):
        return single("untag", target=m[1], value=m[2])
    if m := match(rf"(?:remove|detach) (?:the )?(?:tag |label )#?({TAG}) from ({REF})"):
        return single("untag", target=m[2], value=m[1])
    if m := match(rf"(?:tag|mark|label) ({REF}) (?:as |with )?#?({TAG}(?:(?:,\s*| and )#?{TAG})*)"):
        labels = re.split(r",\s*| and ", m[2].replace("#", ""), flags=re.I)
        return single("tag", target=m[1], value=",".join(labels))
    if m := match(
        rf"{GET} (?:all )?(?:my )?(?:(?:files|references|resources|items|everything) "
        rf")?(?:tagged|marked|labelled|labeled|with (?:the )?tag|by tag) (?:as )?#?({TAG})"
    ):
        return single("find", value=m[1])
    if m := match(
        rf"(?:add |write |attach |leave |save )?(?:a )?note (?:to |for |on )?({REF})(?::| "
        r"saying| that)? (.+)"
    ):
        return single("note", target=m[1], value=m[2].strip("'\""))
    if m := match(
        rf"(?:set|update|change) (?:the )?(?:metadata (?:field )?)?({NAME}) (?:for|on|of) "
        rf"({REF}) (?:to|as) (.+)"
    ):
        return single("meta_set", target=m[2], value=m[1], name=m[3].strip('"'))
    if m := match(
        r"(?:unset (?:the )?(?:metadata )?|remove (?:the )?metadata )"
        rf"(?:field )?({NAME}) (?:from|for|on) ({REF})"
    ):
        return single("meta_unset", target=m[2], value=m[1])
    if m := match(rf"{GET} (?:the )?(?:metadata (?:field )?)?({NAME}) (?:for|on|of) ({REF})"):
        custom = "metadata " in body.lower() or m[1].lower() in {
            "team",
            "priority",
            "environment",
            "version",
            "owner",
        }
        if custom and (m[1].lower() != "owner" or ctx.lookup(m[2]).resource.kind != "endpoint"):
            return single("meta_get", target=m[2], value=m[1])
    return workflows(body, ctx)


def workflows(body: str, ctx: Context) -> Response | None:
    def match(pattern: str) -> re.Match[str] | None:
        return re.fullmatch(pattern, body, re.I)

    if m := match(
        rf"(?:save|pin|remember) (?:aws )?(ec2|s3|rds) (?:instance |database |bucket )?"
        rf"([a-z0-9.-]+) in (?:region )?([a-z0-9-]+) as @?({NAME})"
    ):
        return single("pin_remote", value=f"aws:{m[1].lower()}:{m[2]}:{m[3]}", name=m[4])
    if m := match(
        rf"(?:save|pin|remember) (?:kubernetes |k8s )?pod ([a-z0-9.-]+) "
        rf"in (?:namespace )?([a-z0-9-]+) as @?({NAME})"
    ):
        return single("pin_remote", value=f"k8s:pod:{m[2]}/{m[1]}", name=m[3])
    if m := match(
        rf"(?:inspect|describe|show) (?:live )?(aws|pod|kubernetes) (?:resource |pod )?({REF})"
    ):
        return single("inspect_aws" if m[1].lower() == "aws" else "inspect_pod", target=m[2])
    if m := match(
        rf"(?:map|scan|discover) (aws|pod|kubernetes) (?:dependencies|relationships) "
        rf"(?:of|for) ({REF})"
    ):
        return single("scan_aws" if m[1].lower() == "aws" else "scan_pod", target=m[2])
    if m := match(
        rf"(?:{GET}|select|browse) (?:all )?(?:my )?(?:live |running |saved )?(?:docker |"
        rf"kubernetes |k8s |aws )?({'|'.join(KINDS)})(?: (?:in|from)(?: the)? (?:namespace "
        r"|region )?([a-z0-9-]+))?"
    ):
        kind = KINDS[m[1].lower()]
        if kind in {"ec2", "s3", "rds"} and not m[2]:
            return Question(
                message="Which AWS region? For example, list EC2 instances in us-east-1."
            )
        if "running " in body.lower() or (
            "saved " in body.lower() and kind in {"ec2", "s3", "rds", "container", "image", "pod"}
        ):
            return Question(
                message="Live listing supports a type and scope. Omit the state filter."
            )
        return single("browse", value=kind, name=m[2])
    if m := match(
        rf"(?:{GET}|tail) (?:the )?(?:last )?(?:(\d+) (?:lines? of )?)?(?:docker |"
        rf"container )?logs? (?:from|for|of|on) ({REF})"
    ):
        return single("logs", target=m[2], value=m[1])
    if m := match(
        r"(?:(?:check|preview|simulate|review) (?:a |the )?)?restart (?:of )?(?:container "
        rf")?({REF})"
    ):
        return single("restart_preview", target=m[1])
    if m := match(
        rf"(?:{GET}|follow|locate) (?:the )?(?:git |docker )?(repository|repo|image|owner|"
        rf"executable|changed files) (?:of|for|from|behind) ({REF})(?: (?:and )?save (?:it "
        rf")?as @?({NAME}))?"
    ):
        return single(
            "follow",
            target=m[2],
            value="repository" if m[1].lower() == "repo" else m[1].lower().replace(" ", "-"),
            name=m[3],
        )
    if m := match(
        rf"follow ({REF}) (?:to |through |to the )?(repository|image|owner|executable|"
        rf"changed-files)(?: (?:and )?save (?:it )?as @?({NAME}))?"
    ):
        return single("follow", target=m[1], value=m[2].lower(), name=m[3])
    if m := match(
        r"(?:resolve|extract|locate|find) (?:the )?(?:(?:failed |error |diagnostic "
        rf")?(?:files|locations|errors) (?:in|from|for) )?({REF})(?: (?:and )?(?:save "
        rf"(?:them )?)?as @?({NAME}))?"
    ):
        return single("resolve", target=m[1], name=m[2])
    if m := match(
        r"(run|capture|record|save) (?:the )?(?:output of )?git status(?: (?:and "
        rf")?(?:save )?as @?({NAME}))?"
    ):
        return single(
            "run_check" if m[1].lower() == "run" and not m[2] else "capture_check", name=m[2]
        )
    if m := match(
        r"(?:capture|record|run) (?:the |my )?(?:npm )?tests?(?: (?:and )?(?:save (?:the "
        rf")?(?:output )?)?as @?({NAME}))?"
    ):
        return single("capture", name=m[1])
    if m := match(
        rf"(?:merge |combine |run )?(?:ls|list)(?: folders)? ['\"]?({FOLDER})['\"]? (?:and|"
        rf"with|alongside) (?:ls |list )?['\"]?({FOLDER})['\"]? (?:in parallel|together|at "
        r"the same time|simultaneously)"
    ):
        return single("list_pair", value=m[1], name=m[2])
    if m := match(
        rf"(?:merge|combine|run) ['\"]ls ({FOLDER})['\"] (?:and |with )?['\"]ls "
        rf"({FOLDER})['\"](?: in parallel| together)?"
    ):
        return single("list_pair", value=m[1], name=m[2])
    if m := match(
        r"(?:preview|check|detect|analyze)(?: the| for)? (?:merge )?conflicts? (?:between|"
        rf"for) ['\"]?ls ({FOLDER})['\"]? and ['\"]?mkdir \1['\"]?"
    ):
        return single("folder_conflict", value=m[1])
    if m := match(
        r"(review|show|inspect|check|apply|approve|execute) (?:the )?(?:saved |merge "
        r")*plan ([a-f0-9]{12,64})"
    ):
        return single(
            "apply" if m[1].lower() in {"apply", "approve", "execute"} else "plan_show",
            value=m[2].lower(),
        )
    if match(
        r"(?:start |enable |begin )?(?:tracking|track|watch|monitor)(?: changes| files| "
        r"metadata)*(?: (?:in |for )?(?:here|this project|this folder|the current folder|"
        r"\.))?(?: metadata only)?"
    ):
        return single("track")
    if match(
        r"(?:is tracking (?:on|enabled|active)|(?:show |check |get |view )?(?:the "
        r")?(?:tracker|tracking) (?:status|coverage))"
    ):
        return single("track_status")
    if match(
        r"(?:show|check|inspect|review|view) (?:my |the )?(?:privacy|tracking data|"
        r"tracker data)(?: report| settings)?"
    ):
        return single("privacy")
    if match(
        r"(?:preview |review )?(?:the )?(?:purge|clear|cleanup)(?: of)? (?:the "
        r")?(?:tracking|tracker) (?:history|data)"
    ):
        return single("purge_preview")
    if match(
        r"(?:preview|review|check) (?:the )?(?:ai|model) (?:graph |relationship |project "
        r")?discovery"
    ):
        return single("ai_preview")
    if match(
        r"(?:scan|map|build|discover|generate|refresh|create) (?:the |my |this "
        r")?(?:project )?(?:project|graph|resource graph|relationships|dependencies|"
        r"dependency graph)(?: in this project| here| without runtime| offline)?"
    ):
        return single("scan")
    if match(
        r"(?:use ai to discover (?:project )?relationships|discover (?:project "
        r")?relationships (?:with|using) ai)"
    ):
        return single("discover" if ctx.state.provider else "ai_preview")
    if match(
        r"(?:show|display|view|read|see)(?: me)? (?:the |my )?(?:saved )?(?:project |"
        r"dependency |resource )?graph"
    ):
        return single("graph")
    if m := match(
        rf"(?:{GET}|list) (?:everything |all )?(?:that )?(?:depends on|relies on|uses|"
        rf"needs) ({REF})"
    ):
        return single("dependents", target=m[1])
    if m := match(rf"what (?:does|will) ({REF}) (?:need|require|use|depend on|rely on)"):
        return single("dependencies", target=m[1])
    if m := match(rf"(?:enrich|update|refresh|add) ({REF}) (?:with |using )?(.+)"):
        names = {
            "git status": "git.status",
            "git.status": "git.status",
            "last commit": "git.lastCommit",
            "git last commit": "git.lastCommit",
            "git.lastcommit": "git.lastCommit",
            "docker status": "docker.status",
            "docker.status": "docker.status",
            "docker ports": "docker.ports",
            "docker.ports": "docker.ports",
            "docker image": "docker.image",
            "docker.image": "docker.image",
        }
        fields = [names.get(f.strip(), "") for f in re.split(r",| and ", m[2].lower())]
        if not all(fields):
            return Question(message="Which fields? Try git status, last commit or Docker ports.")
        return single("enrich", target=m[1], value=",".join(dict.fromkeys(fields)))
    if m := match(rf"{GET} (?:the )?docker (status|ports|image) (?:on|of|for) ({REF})"):
        return single("enrich", target=m[2], value="docker." + m[1].lower())
    if m := match(
        r"(?:pin|save|remember|bookmark) (?:the |my )?(?:docker )?(container|image|"
        rf"process|port) ([\w.-]+) as @?({NAME})"
    ):
        kind = {"port": "endpoint"}.get(m[1].lower(), m[1].lower())
        target = "tcp://127.0.0.1:" + m[2] if kind == "endpoint" else m[2]
        return single("pin", value=kind + ":" + target, name=m[3])
    return None
