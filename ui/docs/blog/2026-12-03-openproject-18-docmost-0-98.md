---
title: OpenProject 18 and Docmost 0.98.1
date: 2026-12-03T10:42:01Z
authors: erik
---

Two catalog apps have new versions. [OpenProject](app:/apps/openproject) 18.0 is a major release with sprint reports, labels and Jira imports. [Docmost](app:/apps/docmost) 0.98.1 adds link previews, relations in bases, and a trash bin for spaces.

<!-- truncate -->

## OpenProject 18

- **Sprint reports**: every sprint has a report page with burndown and burnup charts.
- **Labels**: label work packages across projects, and filter by them.
- **Imports**: import work packages from CSV files, or migrate from Jira with links, sub-tasks, sprints and tracked time included.
- **Meetings**: vote on agenda items, split long items into slides, and search the minutes.
- **Forums are back**, with mentions and a "mark as solved" button.
- **Per-project type variants**: a work package type can have its own fields and workflow in each project.
- **Security**: 40 security fixes across this release and the maintenance release it follows.

OpenProject 18 also moves to PostgreSQL 18, following OpenProject's own reference deployment. Apps that move from 17 upgrade their database in place the first time they start on 18. You don't need to export or import anything.

## Docmost 0.98.1

- **Link previews**: paste a link and it opens as a card or a mention.
- **Relations in bases**: link rows to rows in another base.
- **Diagram history**: restore earlier versions of Draw.io and Excalidraw diagrams.
- **Space trash**: deleted spaces move to a trash bin, and workspace admins can restore them.
- **Verified pages**: a search filter that shows verified pages only.
- **New blocks**: list pages by label, or show recently updated pages.

This follows Docmost 0.98.0 from November 21, which added page covers, user profiles, and a choice of which page opens when someone visits a space.
