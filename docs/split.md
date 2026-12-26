# Split

A long build or test run, of two hours or more, run as one job loses all its work when the machine stops it, and some hosted runners stop a job at two hours. Split cuts the run into slots of about 50 minutes or less, runs them side by side where they don't depend on one another, puts each slot on a machine of its own choosing, and checks at the end that every slot ran and passed. It builds on [Offload](offload.md), which runs a long job away from an agent's sandbox.

- **The plan comes from earlier timings.** `split.toml` lists the parts of the run, each with the minutes it took last, its command and what it waits for. The action's `plan` step packs them into slots, longest first, so that no slot runs more than `slot_minutes`. A part that waits for another runs in a later wave.
- **A part longer than a slot carries on from a saved point.** Mark it `resume = true`. It is cut into pieces, one a slot and one wave after another, and each piece is told `SPLIT_PIECE` and `SPLIT_PIECES`. A piece saves its state in the folder `$SPLIT_STATE`, and the workflow carries that folder to the next wave, where the next piece finds it. Split cannot cut a part that cannot carry on, and says so. A part that resumes is not also compared on another machine (`cross`): each machine would need saved points of its own.
- **Timings that are compared stay together.** Parts with the same `together` name run in one slot, in the order given, so on one machine and one processor.
- **Each slot takes its own machine.** `machines` gives the order in which slots take them, and a part may name the machines it accepts. When a machine is out of free minutes or does not start, run again with `avoid` that machine, `only` the parts that did not report (`part`, or `part:piece`), and `earlier` the id of the run they did not report in: the check then counts that run's results beside the new ones. A slot is named for what it runs, so its name stays the same with `avoid`. The results are gathered as artifacts of the runs, whichever machine made them.
- **Results that must match are checked across processors.** A part with `cross = ["arm"]` runs again on that machine and writes its result's digest to the file `$SPLIT_DIGEST`, on each machine. The check fails where a digest is missing or the digests differ, so x86 and Arm results are mixed only once they agree. The plan refuses a comparison that cannot be made: a cross machine that is avoided, or one of the same processor as the part's own.
- **A missing slot fails the run.** The last job runs even when a slot failed or was cancelled. The `check` step holds the results to the whole run's list of parts and pieces, not to the slots of one run: it fails unless each of them reported and passed, and it fails on a plan with nothing in it.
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

[`examples/split.yml`](../examples/split.yml) plans, runs two waves of slots and checks them, each step with the action [`actions/split`](../actions/split/action.yml) (`do: plan`, `run` or `check`). Add a job for each further wave that your plan has, up to three, and raise the input `waves` to match: the plan refuses more waves than the workflow runs, and more than three. Each slot's job times out at the slot's minutes and its setup, with ten minutes to spare. The plan, check and empty-wave jobs run on the repository variable `SPLIT_CONTROL`, or on `ubuntu-latest`: set it to a machine of your own where GitHub's hosted minutes may run out. `actions/split/split.py` also runs from the command line (`plan`, `run`, `check`). Every slot uploads its `split-out/` folder, and the check job gathers them all.

## Safety

- The workflow is started by hand or by an agent (`workflow_dispatch`); nothing starts it by itself.
- The commands come from `split.toml` in your repository, never from the inputs of a run. `avoid` and `only` pass through the environment, not into the script.
- A self-hosted runner should serve only your private repositories: see Offload (`docs/offload.md`).
