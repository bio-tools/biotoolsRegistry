# Workflow planner

Open `/workflows/design/` and choose **My workflows** to reopen a saved draft,
**Community** to browse published workflows, or **Compose** to plan a sequence
of bio.tools functions.

1. Select one or more EDAM constraints using data type, format or operation.
   When using data type or format, choose whether to match the input or output.
2. Select **Search functions**. **Matching tools** lists the tools and matching
   functions. Under **Match options**, you can also include related EDAM terms
   and uncertain annotations.
3. Review the evidence for each function you want to add.
4. Add functions as steps, connect them and adjust the design.
5. Sign in to save a private draft. Under **Sharing and draft files**, create an
   unlisted link or explicitly publish the workflow, its notes and your username
   in **Community**. Removing a publication and revoking an unlisted link are
   independent actions. Saving changes makes the draft private again.

Matching respects which data and formats belong to the same function and input
or output. Missing or obsolete annotations are shown as uncertainty, not as a
confirmed match. Search reads live registry data; changes while paging can alter
results, and the interface offers a fresh search.

The EDAM figure lays out functions side by side. Each linked tool name sits
above its input, operation and output. Formats appear with their data types.
Arrows link outputs to the inputs that receive them.
Designs can be imported or exported as portable planning descriptions. They are
not executable workflows and cannot be sent to a workflow engine. The existing
`/workflows` gallery displays annotated images separately from the designer.
