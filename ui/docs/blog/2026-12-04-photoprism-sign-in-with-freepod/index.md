---
title: Sign in to PhotoPrism with Freepod
date: 2026-12-04T16:48:34Z
authors: erik
---

New [PhotoPrism](app:/apps/photoprism) libraries use Sign in with Freepod. Select **Open** on the app's row, sign in with your Freepod account, and you're in your library. There's no separate password to create or keep track of.

<!-- truncate -->

## Signing in

Sign in with Freepod is ticked by default when you deploy PhotoPrism. Your account is the library's administrator, named after your Freepod handle, with your name and email address taken from your Freepod account.

When you sign out, PhotoPrism shows its own sign-in page. Select **Continue with Freepod** to get back in. The name and password fields on that page are for accounts that PhotoPrism manages itself, so they don't apply to you.

Apps that sync photos from your phone, and WebDAV clients, use an app password instead. Create one in PhotoPrism under **Settings → Account → Apps and Devices**.

## Sharing albums

You share photos in PhotoPrism one album at a time, with a link. Open an album, choose **Share** from its menu, and copy the link. Anyone you send it to can view the album in their browser, without an account and without signing in. They see that album and nothing else in your library.

![Albums in PhotoPrism, each of which can be shared with a link](./albums.webp)

You can give a link an expiry date, and delete it to stop sharing. Photos you've marked private stay private, even in a shared album.

## Guests

For family and friends you share with often, there's more. Add their email address to the app's **Access** list on the Freepod dashboard, and they can sign in to your library with their own Freepod account. They start out as a guest with an empty library. Each album whose share link they open while signed in is added to their library and stays there, including photos you add to it later.

That's what a guest can do, and it's how upstream designed the free Community Edition that Freepod runs. Guests can view, search and like the photos in albums shared with them, but they can't see the rest of your library or upload photos of their own. There's no page for managing users or changing roles. Multiple administrators and other roles are part of PhotoPrism's paid editions.

Deleting an album's link takes the album away from everyone who opened it, guests included. Removing someone from **Access** stops them from signing in again.

If you want a photo library where everyone in your family has full accounts of their own, [Immich](app:/apps/immich) does that, and it also signs people in with Freepod.

## Existing libraries

The choice is made once, when you deploy. Libraries created before this keep their own username and password, and a library can't switch either way later. Sharing albums by link works in both.
