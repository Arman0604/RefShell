# Isolated demonstration

With Git, Python and RefShell installed, run
`python -I examples/demo-project/replay.py` from the repository root.
The script copies the source fixture into a new temporary directory,
initializes Git with a synthetic author and sets a private REFSHELL_HOME.
Every command runs as a new process. The script checks status codes,
including the intentional assertion failure and refused deletion.
It removes only its temporary directory on exit. The source tree is unchanged.

Use `--simulated` with the AI extra for an additional recorded provider
response. The response is explicitly simulated and travels through the
typed classifier. It requires no key. The conflict preview uses real local
policy. With `--record` choose a new JSON transcript path for local review.
Render selected frames with Pillow using
`python tools/render_demo.py transcript.json demo.gif FONT_PATH`
and a monospaced font. Review paths before sharing anything.

## Optional live checks

Use a separate disposable project and private REFSHELL_HOME to keep the
fixture after a session. Copy the source folder, initialize a temporary Git
repository, commit its files, and use the commands in the README. Create
src and tests folders before the two listings. After resolving the error,
`ref open '@failedFiles'` requests VS Code at the actual line.
Use `ref track . --metadata-only` in a second terminal with the same home
before editing. Stop with Ctrl+C. Then try `ref timeline . --last 1h --all`
or `ref timeline . --last 1h --ai --provider groq --preview`.

Docker is optional. Use only an isolated engine with disposable data.
The sample Compose file declares PostgreSQL and Redis health checks and
publishes no host ports. Set REFSHELL_DEMO_PASSWORD privately and use a
new unique Compose project name in COMPOSE_PROJECT_NAME for the session.
From the copied source directory run `docker compose up -d --wait database redis`.
Use `docker compose ps` to get the exact generated name. Replace NAME in
`ref pin container:NAME --as database`. Close RefShell, then reopen it
with the same data directory. Try `ref follow '@database' --to image`,
`ref tag '@database' review` and `ref find --tag review`.
Run `docker compose down` only in this fixture with the original project name.
For the separate verified readiness and test contract see
[the disposable MERGE example](../../docs/commands.md#database-readiness-example).
Do not apply any proposed restart outside an isolated fixture.
