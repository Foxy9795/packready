# Check an Obsidian vault before travelling

Scan the folder you plan to take, including its attachments. PackReady works locally without an Obsidian plug-in.

[Explore a sample report](https://foxy9795.github.io/packready/) or download the [Windows app](https://github.com/Foxy9795/packready/releases/latest). With Python 3.11+ you can also run these commands in a virtual environment.

```sh
python -m pip install packready
packready ui "path/to/My Vault"
```

## A two-minute rehearsal

Use a temporary folder with three files. A plain text editor is enough.

**Packing.md**

```markdown
[[Itinerary]]
![[map.png]]
%% ![[old.jpg]] %%
```

**Itinerary.md**

```text
Arrive by 10.
```

**Board.canvas**

```json
{"nodes":[{"id":"note","type":"file","file":"Checklist.md","x":0,"y":0,"width":250,"height":100}],"edges":[]}
```

Run `packready scan "path/to/temporary-folder" --fail-on blockers`. Expect two missing files.

| Finding | Where to look | How to resolve it |
| --- | --- | --- |
| map.png | Packing.md, line 2 | Put the map in the folder or correct the embed. |
| Checklist.md | Board.canvas | Add the missing note or relink the card in Canvas. |

The link to Itinerary resolves without the extension. The old photo is inside a paired comment and should be ignored. Add the map and checklist and run the check again. This small fixture should now be clear.

## Before leaving

1. Wait for sync to finish. Make the whole vault available locally.
2. Scan the vault root and review ambiguous references. Check duplicate note names manually.
3. Copy the vault and scan the destination. Open it offline and try the notes, Canvas boards and attachments you rely on.

A clear report covers recognized static references. It cannot verify plug-in queries, remote pages, or whether an image actually opens. Keep reports private if filenames could disclose sensitive information. See [coverage limits](coverage.md).
