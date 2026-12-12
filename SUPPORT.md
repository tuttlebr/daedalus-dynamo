# Getting help with Daedalus Dynamo

Look up the hardware and model in the [recipe guide](docs/model-recipes.md)
and read the [chart contract](charts/dynamo-model/README.md). Give the recipe
path, accelerator type and count, and whether the failure occurs during
rendering, model loading or inference. A local render can isolate a chart issue.

Search [existing issues](https://github.com/tuttlebr/daedalus-dynamo/issues) first.
For help, [open a question](https://github.com/tuttlebr/daedalus-dynamo/issues/new?template=question.yml)
with the revision, what you tried and where you got stuck. Use the
[issue chooser](https://github.com/tuttlebr/daedalus-dynamo/issues/new/choose) for bugs or proposals.
Leave out model tokens, signed download links, private registry names and
rendered Secrets.
[Report vulnerabilities privately](SECURITY.md#report-a-vulnerability).

I maintain this project in my spare time. Replies and releases have no fixed
schedule. If you solve a problem, a short explanation on the issue helps the
next person. See [Contributing](CONTRIBUTING.md) to suggest a documentation fix.

## Accessibility

I want people to be able to use the documentation and tools with a keyboard,
screen reader or plain text display. I haven't verified every combination of
browser, terminal and assistive technology. [Report an accessibility barrier](https://github.com/tuttlebr/daedalus-dynamo/issues/new?template=accessibility.yml)
or open a blank issue if the form itself gets in the way. Describe the task
and what blocked it. You can suggest a design or workaround at any stage.
You don't need to disclose a disability or provide a recording.

Keep a text path from model name to recipe in the [recipe guide](docs/model-recipes.md).
Check terminal output without color. For dashboards, label series and units
and provide a way to read the underlying values without distinguishing colors.
