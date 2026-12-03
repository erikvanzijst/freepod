---
title: Nextcloud now comes with Euro-Office
date: 2026-11-29T17:13:34Z
authors: erik
---

Every [Nextcloud](app:/apps/nextcloud) on Freepod now includes Euro-Office, a modern online office suite. Open a Word, Excel or PowerPoint file in Nextcloud and it opens straight in your browser, ready to edit, with real-time collaboration built in. It installs with one click, on the Free plan too.

<!-- truncate -->

![A Word document open in Euro-Office inside Nextcloud](./editor.webp)

## What it is

Euro-Office is an office suite that runs in the browser: a word processor, spreadsheets and presentations. It's built around the Microsoft Office file formats, so `.docx`, `.xlsx` and `.pptx` files keep their layout when they go back and forth with colleagues who use Microsoft Office. If you know Office 365, the menus and toolbars will feel familiar, just with less Microsoft. Functionally, it sits somewhere between Google Docs and Office 365.

![A spreadsheet open in Euro-Office](./spreadsheet.webp)

## Built into Nextcloud

There's nothing to set up. Euro-Office is already connected to Nextcloud and registered to open Office documents, so clicking a `.docx`, `.xlsx` or `.pptx` file opens it in the editor, and your changes are saved back to Nextcloud. OpenDocument files (`.odt`, `.ods`, `.odp`) open too, and are converted to the Office format when you edit them.

Several people can edit the same document at the same time. **Track Changes** and comments, under **Collaboration**, show who changed what. To let someone else edit a file, share it with them in Nextcloud and choose **Allow editing**.

![Track Changes in Euro-Office, showing who made an edit](./track-changes.webp)


## One account for everything

New Nextcloud installs also use Sign in with Freepod. You and the people you invite sign in with your Freepod accounts, so nobody needs a separate Nextcloud password. You choose who gets in from the app's **Access** list on the Freepod dashboard. The same list works for the other apps that use Sign in with Freepod, such as [Immich](app:/apps/immich), so you add and remove people in one place instead of differently in each app.

## Existing Nextclouds

Every Nextcloud already running on Freepod has been upgraded and includes Euro-Office now. Existing installs keep their own Nextcloud accounts and passwords: Sign in with Freepod is chosen when you deploy, and can't be switched afterwards.

## Why Euro-Office, and not Collabora?

Freepod needed a good office suite, and Euro-Office isn't the only option. [Collabora Online](https://www.collaboraonline.com/) is the other obvious candidate for Nextcloud.

Collabora runs a headless copy of LibreOffice on the server and streams its output to your browser. That works well, but every open document costs server CPU and memory, which makes it heavy to run for many people at once. Euro-Office renders and edits documents in the browser itself, so each person brings their own CPU and memory. That scales much better, and helps keep a Nextcloud with an office suite affordable, even on the Free plan.

There's also a difference in philosophy: Collabora is centered on the OpenDocument Format, while Euro-Office is built around OOXML, Microsoft's file formats. Whether that's a pro or a con depends on who you share documents with.

## Credit where it's due

Euro-Office is a recent fork of [ONLYOFFICE](https://www.onlyoffice.com/), which is built by Ascensio System. They did the hard work of building it. We picked Euro-Office because it's quickly gaining support among large European platforms and software companies.

Try it: deploy [Nextcloud](app:/apps/nextcloud) and upload a Word document.
