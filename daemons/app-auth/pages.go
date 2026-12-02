package main

import (
	"crypto/sha256"
	"embed"
	"encoding/base64"
	"encoding/hex"
	"errors"
	"html/template"
	"io/fs"
	"net/http"
	"net/url"
	"strings"
	"unicode"
	"unicode/utf8"
)

// The broker's and verifier's own pages, in the skin of the Keycloak theme
// they follow (assets/app-auth.css). Fonts, logo and stylesheet are embedded
// and served by the broker at /assets/; nothing is loaded from a third party.
//
//go:embed assets
var assetFS embed.FS

// assetHandler serves the embedded assets. Fonts are fetched cross-origin by
// the verifier's page, which renders on an app's host, so they carry CORS.
func assetHandler() http.Handler {
	sub, err := fs.Sub(assetFS, "assets")
	if err != nil {
		panic(err)
	}
	files := http.StripPrefix("/assets/", http.FileServer(http.FS(sub)))
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if strings.HasSuffix(r.URL.Path, "/") {
			http.NotFound(w, r)
			return
		}
		if strings.HasSuffix(r.URL.Path, ".woff2") {
			w.Header().Set("Content-Type", "font/woff2")
		}
		w.Header().Set("Access-Control-Allow-Origin", "*")
		w.Header().Set("Cache-Control", "public, max-age=86400")
		w.Header().Set("X-Content-Type-Options", "nosniff")
		files.ServeHTTP(w, r)
	})
}

const layout = `<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="referrer" content="no-referrer">
<meta name="robots" content="noindex">
<title>{{.Title}} · Freepod</title>
<link rel="icon" href="{{.Assets}}/logo.svg" type="image/svg+xml">
<link rel="stylesheet" href="{{.Assets}}/app-auth.css?v={{.CSSVersion}}">
</head><body><div class="page">
<a class="brand" href="{{.PlatformURL}}"><img src="{{.Assets}}/logo.svg" alt=""><span>Freepod</span></a>
<main class="card">{{template "body" .}}</main>
<div class="footer">Sign in with Freepod{{if .PlatformURL}} · <a href="{{.PlatformURL}}/legal/privacy">Privacy</a>{{end}}</div>
</div></body></html>`

const (
	iconUser   = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="8" r="4"/><path d="M4 21c0-4 3.6-7 8-7s8 3 8 7"/></svg>`
	iconMail   = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="3" y="5" width="18" height="14" rx="2.5"/><path d="m4 7 8 6 8-6"/></svg>`
	iconAt     = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="4"/><path d="M16 8v5a3 3 0 0 0 6 0v-1a10 10 0 1 0-4 8"/></svg>`
	iconShield = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 3 4.5 6v5.5c0 4.6 3.2 8.4 7.5 9.5 4.3-1.1 7.5-4.9 7.5-9.5V6L12 3z"/><path d="M12 8v4.5M12 16h.01"/></svg>`
	iconAlert  = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M12 7.5v5M12 16.5h.01"/></svg>`
	iconInfo   = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M12 11v5.5M12 7.5h.01"/></svg>`
	iconDone   = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5 12.5 10 17l9-10"/></svg>`
)

var funcs = template.FuncMap{
	"icon": func(name string) template.HTML {
		return template.HTML(map[string]string{
			"user": iconUser, "mail": iconMail, "at": iconAt, "shield": iconShield,
			"error": iconAlert, "info": iconInfo, "done": iconDone,
		}[name])
	},
}

// mustPage returns the layout, with body defined inside it. (Parsing body with
// .New returns the body template itself, which renders without the layout.)
func mustPage(body string) *template.Template {
	t := template.Must(template.New("layout").Funcs(funcs).Parse(layout))
	template.Must(t.New("body").Parse(body))
	return t
}

var pageTmpl = mustPage(`
<div class="badge badge-{{.Kind}}">{{icon .Kind}}</div>
<p class="eyebrow">{{.Eyebrow}}</p>
<h1>{{.Title}}</h1>
<p>{{.Message}}</p>
{{if .Link}}<div class="actions"><a class="btn btn-primary" href="{{.Link}}">{{.LinkText}}</a></div>{{end}}`)

var consentTmpl = mustPage(`
<p class="eyebrow">Sign in with Freepod</p>
{{if .AppName}}<div class="app">
  {{if .AppIcon}}<img class="app-icon" src="{{.AppIcon}}" alt="">{{else}}<div class="app-icon app-initial" aria-hidden="true">{{.AppInitial}}</div>{{end}}
  <div class="app-text">
    <h1>Continue to <span class="host">{{.AppName}}</span>?</h1>
    <p class="app-host">{{.Host}}</p>
  </div>
</div>
{{else}}<h1>Continue to <span class="host">{{.Host}}</span>?</h1>
{{end}}<div class="who">
  <div class="avatar" aria-hidden="true">{{.Initial}}</div>
  <div class="ident">
    <div class="name">{{if .Name}}{{.Name}}{{else}}{{.Email}}{{end}}</div>
    {{if .Name}}<div class="email">{{.Email}}</div>{{end}}
  </div>
  <div class="tag">Signed in</div>
</div>
<p class="section-label">This app will receive</p>
<ul class="grants">
  <li><span class="icon">{{icon "user"}}</span><span><span class="what">Your name</span><span class="value">{{if .Name}}{{.Name}}{{else}}Not set in your account{{end}}</span></span></li>
  <li><span class="icon">{{icon "mail"}}</span><span><span class="what">Your email address</span><span class="value">{{.Email}}</span></span></li>
  {{if .Handle}}<li><span class="icon">{{icon "at"}}</span><span><span class="what">Your handle</span><span class="value">{{.Handle}}</span></span></li>
  {{end}}</ul>
<div class="callout">{{icon "shield"}}<div><strong>This app is run by a Freepod user, not by Freepod.</strong> What it does with your details is up to its operator.</div></div>
<form method="post" action="/consent">
  <input type="hidden" name="csrf" value="{{.CSRF}}">
  <div class="actions">
    <button class="btn btn-primary" type="submit" name="decision" value="allow">Continue</button>
    <button class="btn btn-ghost" type="submit" name="decision" value="deny">Cancel</button>
  </div>
</form>
<p class="fineprint">You'll only be asked once for this app.</p>`)

// cssVersion busts the day-long asset cache whenever the stylesheet changes.
var cssVersion = func() string {
	b, err := assetFS.ReadFile("assets/app-auth.css")
	if err != nil {
		panic(err)
	}
	sum := sha256.Sum256(b)
	return hex.EncodeToString(sum[:6])
}()

// chrome is what every page needs to find its assets and its way home.
type chrome struct {
	Assets      string // absolute: the verifier's page renders on an app host
	PlatformURL string // https://<domain>
}

func (chrome) CSSVersion() string { return cssVersion }

func newChrome(loginURL string) chrome {
	c := chrome{Assets: loginURL + "/assets"}
	if u, err := url.Parse(loginURL); err == nil {
		c.PlatformURL = u.Scheme + "://" + strings.TrimPrefix(u.Host, "login.")
	}
	return c
}

type page struct {
	chrome
	Kind     string // error | info | done
	Eyebrow  string
	Title    string
	Message  string
	Link     string
	LinkText string
}

type consentView struct {
	chrome
	Title string
	Host  string
	// AppName and AppIcon are the deployment's own name and icon URL. The
	// owner chooses the name, so the page always shows Host beside it.
	AppName    string
	AppIcon    string
	AppInitial string
	Email      string
	Name       string
	Handle     string
	Initial    string
	CSRF       string
	// FormAction is one more form-action source, for a native app's scheme.
	FormAction string
}

func securityHeaders(w http.ResponseWriter, c chrome, imgSrc string, formAction ...string) {
	origin := originOf(c.Assets, "'self'")
	img := origin
	if imgSrc != "" {
		if o := originOf(imgSrc, ""); o != "" && o != origin {
			img += " " + o
		}
	}
	h := w.Header()
	h.Set("Content-Type", "text/html; charset=utf-8")
	h.Set("Cache-Control", "no-store")
	h.Set("X-Frame-Options", "DENY")
	h.Set("X-Content-Type-Options", "nosniff")
	// form-action allows https: because the consent POST answers with a
	// redirect to the app's host, and browsers apply form-action to redirects.
	h.Set("Content-Security-Policy", "default-src 'none'; style-src "+origin+"; font-src "+origin+
		"; img-src "+img+"; form-action "+strings.Join(append([]string{"'self'", "https:"}, formAction...), " ")+
		"; frame-ancestors 'none'; base-uri 'none'")
	h.Set("Referrer-Policy", "no-referrer")
}

func originOf(raw, fallback string) string {
	if u, err := url.Parse(raw); err == nil && u.Host != "" {
		return u.Scheme + "://" + u.Host
	}
	return fallback
}

func renderPage(w http.ResponseWriter, status int, p page) {
	if p.Kind == "" {
		p.Kind = "error"
	}
	if p.Eyebrow == "" {
		p.Eyebrow = "Sign in with Freepod"
	}
	securityHeaders(w, p.chrome, "")
	w.WriteHeader(status)
	pageTmpl.Execute(w, p)
}

func renderConsent(w http.ResponseWriter, v consentView) {
	v.Title = "Continue to " + v.Host
	if v.AppName != "" {
		v.Title = "Continue to " + v.AppName
		v.AppInitial = initial(v.AppName, v.Host)
	}
	v.Initial = initial(v.Name, v.Email)
	if v.FormAction != "" {
		securityHeaders(w, v.chrome, v.AppIcon, v.FormAction)
	} else {
		securityHeaders(w, v.chrome, v.AppIcon)
	}
	w.WriteHeader(http.StatusOK)
	consentTmpl.Execute(w, v)
}

func initial(name, email string) string {
	for _, s := range []string{name, email} {
		if r, _ := utf8.DecodeRuneInString(strings.TrimSpace(s)); r != utf8.RuneError && unicode.IsLetter(r) {
			return string(unicode.ToUpper(r))
		}
	}
	return "?"
}

func decodeNonceHash(s string) ([]byte, error) {
	b, err := base64.RawURLEncoding.DecodeString(s)
	if err != nil || len(b) != 32 {
		return nil, errors.New("bad nonce hash")
	}
	return b, nil
}

// The no-access page renders in the app's place, on the app's own host or on
// the login host when the broker refuses someone at sign-in, so it takes the
// look of the platform's placeholder for a deployment without an app
// (products/custom/placeholder/index.html) rather than the broker's card, and
// loads nothing: its only style is inline, admitted by hash.
const noAccessStyle = `
:root{color-scheme:light dark;--bg:#fcfcfb;--fg:#1a1a18;--muted:#71716a;--rule:#e4e4de;--dot:#b8b8ae}
@media (prefers-color-scheme:dark){:root{--bg:#161614;--fg:#edece7;--muted:#99988e;--rule:#2e2e2a;--dot:#5d5d55}}
*{box-sizing:border-box}html,body{height:100%}
body{margin:0;display:flex;align-items:center;justify-content:center;padding:2rem 1.5rem;background:var(--bg);color:var(--fg);font-family:ui-sans-serif,system-ui,-apple-system,"Segoe UI",Roboto,"Helvetica Neue",Arial,sans-serif;line-height:1.6;-webkit-font-smoothing:antialiased;-moz-osx-font-smoothing:grayscale}
main{max-width:30rem;text-align:center}
.dot{width:.5rem;height:.5rem;margin:0 auto 2rem;border-radius:50%;background:var(--dot)}
h1{margin:0 0 .75rem;font-size:1.375rem;font-weight:600;letter-spacing:-.012em}
p{margin:0 0 .75rem;color:var(--muted);font-size:.9375rem;text-wrap:pretty}
a{color:var(--fg)}
.switch{margin-top:1.5rem}
footer{margin-top:2.5rem;padding-top:1.5rem;border-top:1px solid var(--rule);color:var(--muted);font-size:.8125rem;letter-spacing:.02em}
`

var noAccessPage = template.Must(template.New("no-access").Parse(`<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="referrer" content="no-referrer">
<meta name="robots" content="noindex">
<title>No access to {{.App}}</title>
<style>` + noAccessStyle + `</style>
</head><body><main>
<div class="dot" aria-hidden="true"></div>
<h1>You don't have access to {{.App}}</h1>
<p>{{if .Named}}{{.App}} at {{end}}<a href="{{.URL}}">{{.URL}}</a> is open only to the people its owner has added, and the account you are signed in with, {{.Email}}, is not one of them.</p>
<p>If you should have access, ask whoever shared the link to add {{.Email}}.</p>
<p class="switch"><a href="{{.SignOut}}">Sign out to use another account</a></p>
<footer>Freepod</footer>
</main></body></html>`))

var noAccessCSP = func() string {
	sum := sha256.Sum256([]byte(noAccessStyle))
	return "default-src 'none'; style-src 'sha256-" + base64.StdEncoding.EncodeToString(sum[:]) +
		"'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
}()

type noAccessView struct {
	App, URL, Email, SignOut string
	// Named is false when App is only the host, which the address already shows.
	Named bool
}

func renderNoAccess(w http.ResponseWriter, v noAccessView) {
	h := w.Header()
	h.Set("Content-Type", "text/html; charset=utf-8")
	h.Set("Cache-Control", "no-store")
	h.Set("X-Frame-Options", "DENY")
	h.Set("X-Content-Type-Options", "nosniff")
	h.Set("Content-Security-Policy", noAccessCSP)
	h.Set("Referrer-Policy", "no-referrer")
	w.WriteHeader(http.StatusForbidden)
	noAccessPage.Execute(w, v)
}
