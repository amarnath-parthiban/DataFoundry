# Guide for the conversations with data engineers

Prepared on 2027-01-01 for [Talk to three to five data engineers](../../.wayfinder/506-df2-user-conversations.md). The maintainer holds the conversations. Nobody has been asked yet.

The aim is to find out what people did the last time, not whether they like the idea. Ask about one real event, and do not describe DataFoundry until part 2.

## Who to ask

Someone who, in the last two years, had to keep a database running or change it, and did not design it. Three to five people are enough. Leave out anyone whose work with databases is only reading dashboards.

Ask for 45 minutes: 20 for part 1, 20 for part 2, 5 for part 3.

An invitation to adapt:

> I'm working on a tool for people who take over a database nobody documented. I'd like to hear how you handled one, and then watch you try an early version on a sample database. It takes 45 minutes. I won't ask for names, data or your company's schema, and I'll only publish your role and what failed.

## Part 1: the last time (before showing anything)

1. Tell me about the last database you took over that had little or no documentation. What did you have to do with it?
2. What did you do in the first hour? In the first week?
3. About how many tables did it have? How many of them did you end up caring about?
4. What could you connect to: production, a replica, a restored backup, a test copy?
5. Were you allowed to copy its data to your own machine? Who decided that?
6. How did you find out which tables join to which? How did you check you were right?
7. Did a join turn out to be wrong? What happened?
8. What did you write down, and who read it?
9. What did you have to ask somebody, because the database could not tell you?
10. What had you tried already: a tool, a script, a catalog, an AI assistant? Why did you stop, or keep using it?

Listen for a cost: hours, a broken report, a change that was put off. If nothing was hard, that is a result. Write it down.

## Part 2: the demo (watch, do not help)

They need Git, [uv](https://docs.astral.sh/uv/) and a clone of the repository. Do this before the conversation if their time is short, and record which of you did it.

```sh
uv sync
uv run datafoundry demo
```

The page opens on Chinook, a small music shop, with its declared keys removed.

1. Say only: "This is a database somebody left you. Find out how its tables fit together." Then stay quiet.
2. Note where they look first, where they stop, and every word they ask about.
3. Ask them to pick one join they would rely on and one they would not. Ask why.
4. Ask them to accept or reject a Relationship.
5. Ask: "What would you send to a colleague from here?"

If they are stuck for three minutes, help, and record where.

## Part 3: their own database

1. Could you run this on a database of your own, on your own machine?
2. What would stop you: permission, setup, size, the kind of database, the copy on your disk?
3. Would you send back a list of counts, with no names or values in it?

## What the answers would change

| If you hear | Then |
| --- | --- |
| Most had only production to connect to | Reopen the source decision in [ticket 505](../../.wayfinder/505-df2-first-user-and-workflow.md) |
| Most were not allowed to copy data | The temporary copy, and leaving out columns, matter more than planned |
| Most had far more than 300 tables | The size target in ticket 505 is wrong |
| Most used a kind of database DataFoundry cannot read | New connectors come back into scope |
| Nobody wrote a document for anyone | The main result in ticket 505 is in doubt |
| Nobody mentions joins as a difficulty | The choice of the first workflow is in doubt |

Three to five people show what can go wrong. They cannot show how common it is, so read "most" as a reason to look again, not as proof.

## Later: the first trial of the document

After about 100 hours of building, one person runs a plain document on their own database ([What fits in Phases 0 to 2](../../.wayfinder/507-df2-scope-and-budget.md)). Before they start, they write down one question about the database that they cannot answer. Afterwards, ask:

1. Did it answer the question you wrote down? How long did you spend, not counting the analysis?
2. Was any join wrong that was shown as certain?
3. Did you know a join that it missed? Did you want to add it?
4. Was knowing each table's role enough, or did you want the tables grouped into things like "customer" and "order"? 65 planned hours depend on this answer.
5. Did you send the document to anyone? What did they ask?

## Notes to keep

One short block for each person, in ticket 506. No name, employer, schema, table name or data.

```
Role and years with databases:
Last undocumented database: kind, rough number of tables, what they could connect to, could they copy it:
What was hard, and what it cost:
How they found joins:
Demo: who set it up, where they stopped, words they asked about, minutes to a first decision:
Would they run it on their own database, and what stops them:
```
