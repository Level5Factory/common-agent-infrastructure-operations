# Split

A long build or test run, of two hours or more, run as one job loses all its work when the machine stops it, and some hosted runners stop a job at two hours. Split cuts the run into slots of about 50 minutes or less, runs them side by side where they don't depend on one another, puts each slot on a machine of its own choosing, and checks at the end that every slot ran and passed. It builds on Offload (`docs/offload.md`, which pull request #66 brings), which runs a long job away from an agent's sandbox.

- **The plan comes from earlier timings.** `split.toml` lists the parts of the run, each with the minutes it took last, its command and what it waits for. The action's `plan` step packs them into slots, longest first, so that no slot runs more than `slot_minutes`. A part that waits for another runs in a later wave.
- **A part longer than a slot carries on from a saved point.** Mark it `resume = true`. It is cut into pieces, one a slot and one wave after another, and each piece is told `SPLIT_PIECE` and `SPLIT_PIECES`. The part saves its own state where the next piece finds it (an artifact, a cache, a file it uploads). Split cannot cut a part that cannot carry on, and says so.
- **Timings that are compared stay together.** Parts with the same `together` name run in one slot, in the order given, so on one machine and one processor.
- **Each slot takes its own machine.** `machines` gives the order in which slots take them, and a part may name the machines it accepts. When a machine is out of free minutes or does not start, plan again with `--avoid` that machine, and with `--only` the slots that did not report, to run those again elsewhere. The results are gathered as artifacts of the run, whichever machine made them.
- **Results that must match are checked across processors.** A part with `cross = ["arm"]` runs again on that machine and writes its result's digest to the file `$SPLIT_DIGEST`. The check fails where the digests differ, so x86 and Arm results are mixed only once they agree.
- **A missing slot fails the run.** The last job runs even when a slot failed or was cancelled. The `check` step fails unless every slot of the plan reported, passed, and ran each of its parts.
- **The minutes are counted.** The plan gives the minutes of one whole run, of the split (each slot adds `setup_minutes` of its own), and how long the waves take one after another, so you can see what the split costs.

## Settings

```toml
slot_minutes = 50
setup_minutes = 4
machines = ["service", "hosted"]

[machine.service]
runs_on = "service-4vcpu-ubuntu-2404"   # the label a hosted runner service gives its machines
arch = "x64"

[machine.hosted]
runs_on = "ubuntu-latest"
arch = "x64"

[[part]]
name = "unit"
minutes = 30
command = "make unit"

[[part]]
name = "long-fuzz"
minutes = 140
command = "make fuzz PIECE=$SPLIT_PIECE OF=$SPLIT_PIECES"
resume = true
after = ["unit"]
```

## The workflow

[`examples/split.yml`](../examples/split.yml) plans, runs two waves of slots and checks them, each step with the action [`actions/split`](../actions/split/action.yml) (`do: plan`, `run` or `check`). Add a job for each further wave that your plan has, up to three, and raise the input `waves` to match: the plan refuses more waves than the workflow runs. `actions/split/split.py` also runs from the command line (`plan`, `run`, `check`). Every slot uploads its `split-out/` folder, and the check job gathers them all.

## Safety

- The workflow is started by hand or by an agent (`workflow_dispatch`); nothing starts it by itself.
- The commands come from `split.toml` in your repository, never from the inputs of a run. `avoid` and `only` pass through the environment, not into the script.
- A self-hosted runner should serve only your private repositories: see Offload (`docs/offload.md`).
