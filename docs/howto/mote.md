# Try mote, a lightweight agent

[mote](https://github.com/slavingia/mote) is a small terminal agent: about 2,300
lines of Python with no dependencies, and four tools. It suits people who want a
lighter option than OpenCode, or an agent small enough to read in full.

> [!WARNING]
> **Experimental.** The steps below were run once in a live `acq` 4.3.0 sandbox on an
> Apple Silicon Mac. Everything worked up to the model's reply, which USAi refused
> because that key's budget was spent, so a full answer hasn't been seen yet. mote
> isn't among the authorized agents in [AGENTS.md](../../AGENTS.md), so check with
> your team before using it for work.

**mote never asks for permission.** Every command the model asks for runs, so the
sandbox is the only boundary. Use it only inside an `acq` sandbox, and start with a
folder you can afford to lose.

## Set it up

You need `acq` and a USAi key, as in the
[quickstart](../../README.md#5-minute-quickstart). mote is installed by an
[`acq` kit](https://github.com/slavingia/mote-acq-kit), pinned here to one commit.

1. From your project folder, create a sandbox with the kit:

   ```bash
   acq create --name mote-test opencode \
     --kit 'git+https://github.com/slavingia/mote-acq-kit.git#ref=a576689e632e3df216d3dff4e3c4d71f386d6bea&dir=acq-kits/mote' .
   ```

   `opencode` stays in the command because mote is added beside it, not as an
   `acq` agent of its own.

   The first sandbox on a computer downloads about 1.2 GB and uses about 4 GB of
   disk, so give it several minutes. Later ones take about a minute.

2. Open a shell in the sandbox:

   ```bash
   acq shell mote-test
   ```

3. Inside it, start mote. The first run asks who owns the agent:

   ```bash
   mote
   ```

mote uses the provider and models `acq` selected, which is USAi by default. To pick
another model, run `mote -m MODEL_ID`.

## Check that it works

Inside the sandbox, ask it something that needs a tool:

```bash
mote 'what files are in this folder?'
```

The reply should name your real files.

If mote says it was `rate limited` and waiting doesn't help, your USAi key may have
used its budget for the billing cycle. Ask the USAi team for more.

## Remove it

This deletes the sandbox and everything mote saved in it:

```bash
acq rm mote-test
```

Report problems with the kit in
[its own repository](https://github.com/slavingia/mote-acq-kit/issues).
