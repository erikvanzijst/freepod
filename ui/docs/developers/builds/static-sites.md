---
title: Static sites
---

# Static sites

A project of HTML, CSS, images and other files, with no server code, deploys as it is. Railpack builds it as a static site when the project root has an `index.html`, or the site is in a `public/` directory, and serves the files with [Caddy](https://caddyserver.com) on `$PORT`. There is no server to write and no start command to set.

## Example

```html title="index.html"
<!doctype html>
<html lang="en">
  <head>
    <meta charset="utf-8">
    <title>Hello from Freepod</title>
    <link rel="stylesheet" href="style.css">
  </head>
  <body>
    <h1>Hello from Freepod</h1>
    <p><a href="about">About</a></p>
  </body>
</html>
```

With `index.html`, `about.html` and `style.css` in a directory, `freepod init` and `freepod deploy` publish the site.

## How requests are answered

- A path is served from the file of that name. `/about` is answered by `about.html` or `about/index.html` when there is no file named `about`.
- A path with no matching file is answered with `404.html` when the site has one.
- Files are compressed, and `/health` answers `200` for health checks.

## Keep the language files out

Railpack checks for languages before it checks for a static site, so a `package.json`, `requirements.txt` or other language manifest in the project root makes it build an app in that language, which needs a server and a start command of its own. Leave them out of a static site.

A single-page app built with Vite, Astro, Create React App or Angular is the exception: when its `package.json` has a `build` script and no `start` script, Railpack builds it and serves the build output the same way, sending paths with no matching file to `index.html`. See [Railpack: Node.js](https://railpack.com/languages/node#static-sites).
