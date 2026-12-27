# Issue forms for everybody

GitHub shows a form to people who open an issue. Most projects need the same few, so they are written once, here, and every organization can reuse them:

| File | For |
| --- | --- |
| [`bug_report.yml`](../.github/ISSUE_TEMPLATE/bug_report.yml) | Something does not work, or the documentation is wrong |
| [`change_request.yml`](../.github/ISSUE_TEMPLATE/change_request.yml) | A wish or an idea |
| [`question.yml`](../.github/ISSUE_TEMPLATE/question.yml) | A question about how to use the project |
| [`pull_request_template.md`](../.github/pull_request_template.md) | The first text of a pull request |

They are made for a person who found the project today. They use no word that only its makers know, and ask for no more than an answer needs. They name no project and hold no links, so the same file is true in every repository, public or private. This repository uses them too: [open an issue](https://github.com/Level5Factory/common-agent-infrastructure-operations/issues/new/choose) to see them.

## Use them in your organization

GitHub takes the forms for repositories without any of their own [only from the public repository `.github` of the same owner](https://docs.github.com/en/communities/setting-up-your-project-for-healthy-contributions/creating-a-default-community-health-file). So each organization, or person, needs one copy there. You can copy the four files by hand. [Shared files](copies.md) also keeps them up to date, and says when one is not the same any more:

1. Delete older files of your `.github` repository that ask the same under another name, such as a `PULL_REQUEST_TEMPLATE.md` in capitals.
2. Write this into `copies.toml` there, at the top of the repository. If you have that file already, add it below the rest:

   ```toml
   [forms]
   from = "https://github.com/Level5Factory/common-agent-infrastructure-operations"
   commit = ""  # the update fills it in
   files = [
     ".github/ISSUE_TEMPLATE/bug_report.yml",
     ".github/ISSUE_TEMPLATE/change_request.yml",
     ".github/ISSUE_TEMPLATE/question.yml",
     ".github/pull_request_template.md",
   ]
   ```

3. Bring the files. `--overwrite` replaces what you have under the same names, and `forms` keeps it to this one table. Look at `git diff` before you commit:

   ```sh
   git clone https://github.com/Level5Factory/common-agent-infrastructure-operations ../agent-tools
   python3 ../agent-tools/tools/copies.py update forms --overwrite
   ```

4. Add the kind `copies` to your [checks](checks.md), so that nobody changes a copy by hand. To get newer versions, run `update` again.
5. What names a place stays yours. Links beside the forms go into your own `.github/ISSUE_TEMPLATE/config.yml`:

   ```yaml
   blank_issues_enabled: true
   contact_links:
     - name: Getting help
       url: https://github.com/your-org/.github/blob/main/SUPPORT.md
       about: Where to look, and where to ask
   ```

6. Have a `SECURITY.md` in the same repository, because the first form sends security problems there.

The labels are `bug`, `enhancement` and `question`, which GitHub gives to every new repository. Where one is missing, the issue simply gets no label.

## A form of its own for one project

A project adds a form if it needs an answer every time that the general ones don't ask for. The [request for a tool](../.github/ISSUE_TEMPLATE/tool-request.yml) here is one. For anything less, a sentence in the README does.

**One form of its own hides all the general ones.** As soon as a repository has a form or a `config.yml`, GitHub shows none of the forms and links from your `.github` repository there. The text for pull requests still comes from it. A visitor with a question then finds only the special form. So copy the general ones beside it, in the same way, from your organization's `.github` repository, together with the links. Leave out `config.yml` if there is none:

```toml
[forms]
from = "https://github.com/your-org/.github"
commit = ""
files = [
  ".github/ISSUE_TEMPLATE/bug_report.yml",
  ".github/ISSUE_TEMPLATE/change_request.yml",
  ".github/ISSUE_TEMPLATE/question.yml",
  ".github/ISSUE_TEMPLATE/config.yml",
]
```

A good form of your own:

- has a name that says what the visitor wants, such as "Ask for a tool", and not what you call it;
- explains each word that comes from your project, or leaves it out;
- requires only what you can't work without, and says that "unknown" is an answer;
- says that everybody can read it, if the repository is public.

## Change a general form

Change it here, by pull request. It reaches an organization with its next `update`. A name or a link would be wrong elsewhere. A test refuses links, mentions and the name of this owner, so look for other names yourself.

Do you want one form to be different only for you? Take it out of your `copies.toml`. From then on it is yours.

The forms are GitHub's. Another code host needs files of its own, with the same questions.
