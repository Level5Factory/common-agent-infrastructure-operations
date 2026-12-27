# Offload: long jobs away from an agent's sandbox

An agent that runs a long job in its own sandbox pays for it twice. The sandbox's time comes out of the same allowance as the agent's work, and the agent spends more while it waits and looks again. A sandbox may also restart and lose the job, and it stops when the agent's session ends.

So a long job runs on another machine, and the agent hears when it ends:

- **A workflow starts it.** [`examples/offload.yml`](../examples/offload.yml) runs a command by hand (`workflow_dispatch`). An agent starts it with one call and ends its turn.
- **One input picks the machine:** a GitHub-hosted runner, or a self-hosted runner of yours with the label `offload`. The workflow is the same for both. A hosted runner service is asked for by its own label: put that label in the workflow's `runs-on`. The inputs `keep` and `show` go to the action as they are. The job's `timeout-minutes` is 355, as a GitHub-hosted job ends at six hours: raise it in your copy of the workflow for longer jobs on a runner of your own.
- **Its outputs are kept when it stops.** The paths given in `keep` are kept as an artifact, also when the command fails or the job runs out of time. None are kept by default. `offload-out/output.log` is the raw output with nothing hidden (GitHub hides secrets only in the job's log), and whoever can read the repository can download an artifact, so name it only where the output holds no secret. A new run starts from the beginning: a job that should go on where it stopped has to skip its finished parts itself, from state that it puts back from that artifact.
- **Nobody polls.** At the end, the workflow writes the result as a comment on the issue or pull request that it was given. An agent that watches that issue or pull request is woken by the comment. No comment comes if the job never starts (no runner with its label is online), if a step before the action fails (the checkout, say), if `tell` names no number, if the machine is lost, or if the job outlives the workflow's token (about a day): an agent that has heard nothing by then looks at the run itself.
- **The comment shows no output unless asked.** GitHub hides secrets only in the job's log, not in a comment, so the last lines are posted only with the input `show`, each cut short and with the environment's tokens, keys and passwords taken out, whole where a value runs over several lines. That goes by the names of the variables (TOKEN, SECRET, PASSWORD, PASSWD, KEY, CREDENTIAL): a secret in a variable of another name, or written into the command itself, is posted as it is. So is a value shorter than six characters.
- **A process left running does not hold the job.** Once the command's shell ends, its output is copied for five seconds more and the step ends with the shell's status, even where a background process still runs.

## Which machine

Read on 24 December 2026, from each provider's own pages. Prices change; read them again before you choose.

| Where | What you get | Fits |
| --- | --- | --- |
| GitHub-hosted runner, public repository | 4 cores and 16 GB, free, at most 6 hours a job | public repositories |
| GitHub-hosted runner, private repository | 2 cores and 8 GB, at most 6 hours. The plan includes $12 (Free) or $18 (Team) a month, then about $0.006 a minute; without a payment method, use stops there | short and middling jobs; a stopgap for long ones |
| A hosted runner service, such as Blacksmith | runners of other providers that a workflow asks for by a label, once the provider's GitHub app is installed on the repository: often more cores than GitHub's own for the money, with free minutes each month, each job in a machine of its own. Read the provider's limits on a job's time and its processor | long jobs without a machine of your own |
| A rented machine as a self-hosted runner | for example 4 dedicated x86 cores and 16 GB for about €73 a month, billed by the hour; shared cores cost far less. Using your own runner costs nothing on GitHub | long jobs, every day, in private repositories |
| A computer of your own as a self-hosted runner | free, while it is on | the same, at no cost |
| Oracle Cloud Always Free | 2 Arm cores and 12 GB in all; a machine that stays idle for a week may be taken back | light jobs that may run on Arm |
| Google Cloud free tier | one very small machine | too small for long jobs |
| GitHub Codespaces | billed by the hour; a session stops after at most 4 hours without input | interactive work, not unattended jobs |
| Agent37 | per-minute sandboxes and virtual machines on shared host cores, up to 8 vCPUs and 64 GB as a virtual machine with an Ubuntu template, about $0.003 a vCPU-hour as a virtual machine; no runtime limit is stated, nor whether you get root or systemd | a trial as a cheap runner, where shared cores are good enough |
| Gitpod (now Ona) | its cloud plans for individuals ended in 2026 | none |
| Modal | $30 of free use a month, about $0.05 a core-hour, up to 24 hours a run; needs a token kept as a secret | bursts of many short jobs |

**Dedicated or shared cores.** A job that only has to finish runs well on shared cores. A job that times code, such as a benchmark, needs steady timings: on shared cores another customer's load shows up as noise, so take dedicated cores for it, or run its timed part twice and keep the better time.

**How many cores.** Count the processes that the job runs at once. More cores than that do not make it faster.

**Arm or x86.** Results that must agree to the last bit across machines, such as stored reference outputs, may differ between Arm and x86. Use the architecture that the results were made on.

## Safe use

- **Only private repositories.** A self-hosted runner runs whatever a workflow asks of it. In a public repository anybody can open a pull request, so GitHub's own guidance is not to use one there.
- **A runner group** that only your private repositories may use.
- **No secrets on the machine.** Jobs get the workflow's token, which ends with the job. The runner's own credentials are in its folder, which the jobs' user can read and change: a job can take over the runner for later jobs, which is one more reason to let only your own repositories use it.
- **A user without sudo** for the jobs, security updates turned on, and a firewall that lets in only SSH. [`tools/runner_setup.sh`](../tools/runner_setup.sh) does all three.

## Set up a machine

These steps are yours. Nobody else should handle the machine's password, your SSH key or the runner's token.

1. Rent a machine with Ubuntu 24.04, with your SSH key, or use a computer of your own with it.
2. Sign in to it and run the setup: `sudo bash runner_setup.sh`. Compare the runner's checksums at its top with the notes of that release first. Add `--python 3.9` and the like for further Pythons, and `--label NAME` for other labels.
3. Register the runner as the script says at its end, from the settings of your repository or organization (an organization can limit a runner group to its private repositories).

From then on, start the workflow with the input `machine` set to `self-hosted`.
