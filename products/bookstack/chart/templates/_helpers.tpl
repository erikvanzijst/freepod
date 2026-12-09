{{- define "bookstack.labels" -}}
app.kubernetes.io/instance: {{ .Release.Name }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
app.kubernetes.io/part-of: bookstack
helm.sh/chart: {{ printf "%s-%s" .Chart.Name .Chart.Version | quote }}
{{- end -}}

{{- define "bookstack.componentSelector" -}}
app.kubernetes.io/name: {{ .name }}
app.kubernetes.io/instance: {{ .root.Release.Name }}
{{- end -}}

{{- define "bookstack.appTag" -}}
{{- required "image.tag is required" .Values.image.tag | toString -}}
{{- end -}}

{{/*
The owner account's name: the platform's name for the owner, cut to the 100
characters BookStack's profile allows, else `admin.name`. create-admin refuses
a name shorter than two characters, which would fail the first start.
*/}}
{{- define "bookstack.ownerName" -}}
{{- $name := regexFind "^.{0,100}" (.Values.caelus.owner.name | default "" | trim) | trim -}}
{{- if regexMatch "^.{2,}$" $name -}}
{{- $name -}}
{{- else -}}
{{- .Values.admin.name -}}
{{- end -}}
{{- end -}}

{{/*
A generated credential, stable across upgrades: the value already in the named
Secret wins, then an explicit value, then a fresh one. Every credential here
seeds state that cannot follow a change -- the MySQL data directory, the owner
account, and APP_KEY, which encrypts stored MFA secrets.
lookup is empty under `helm template`, so a dry run renders a throwaway value.
*/}}
{{- define "bookstack.stableSecret" -}}
{{- $existing := lookup "v1" "Secret" .root.Release.Namespace (printf "%s-%s" .root.Release.Name .secret) -}}
{{- $data := dict -}}
{{- if $existing }}{{- $data = $existing.data -}}{{- end -}}
{{- if hasKey $data .key -}}
{{- index $data .key | b64dec -}}
{{- else if .value -}}
{{- .value -}}
{{- else if .appKey -}}
{{- printf "base64:%s" (randAlphaNum 32 | b64enc) -}}
{{- else -}}
{{- randAlphaNum 24 -}}
{{- end -}}
{{- end -}}

{{- define "bookstack.podLabels" -}}
{{- with .Values.caelus.releaseId -}}
caelus.dev/release-id: {{ . | quote }}
{{- end -}}
{{- end -}}

{{/*
Non-empty when the deployment signs people in with Freepod: `auth.enabled` with
`auth.protocol: oidc`, the only protocol this chart speaks.
*/}}
{{- define "bookstack.sso" -}}
{{- if and .Values.auth.enabled (eq (.Values.auth.protocol | default "header") "oidc") -}}true{{- end -}}
{{- end -}}

{{/*
Fails the render when SSO is on without what it needs: the access list, since
BookStack creates an account for whoever the provider admits; the reconciler's
OIDC client; and the owner's subject, the only key BookStack finds an account
by when it signs someone in.
*/}}
{{- define "bookstack.ssoRequired" -}}
{{- if include "bookstack.sso" . -}}
{{- if ne (.Values.auth.access | default "anyone") "listed" -}}
{{- fail "bookstack: auth.protocol oidc needs auth.access listed, because BookStack creates an account for whoever the provider admits" -}}
{{- end -}}
{{- $oidc := .Values.caelus.oidc | default dict -}}
{{- $_ := required "bookstack: auth.enabled with auth.protocol oidc needs caelus.oidc.issuer, which the Caelus reconciler injects" $oidc.issuer -}}
{{- $_ = required "bookstack: auth.enabled with auth.protocol oidc needs caelus.oidc.clientId, which the Caelus reconciler injects" $oidc.clientId -}}
{{- $_ = required "bookstack: auth.enabled with auth.protocol oidc needs caelus.oidc.secretName, which the Caelus reconciler injects" $oidc.secretName -}}
{{- $_ = required "bookstack: auth.enabled with auth.protocol oidc needs caelus.owner.subject, the owner's account at the provider" (.Values.caelus.owner | default dict).subject -}}
{{- end -}}
{{- end -}}

{{/*
Fails an upgrade that switches sign-in. BookStack finds a Freepod sign-in's
account by its subject alone, which password accounts lack, and accounts made
through Freepod have no password anyone knows. A release's mode is the
AUTH_METHOD of its Deployment. lookup is empty under `helm template`, where the
check does nothing.
*/}}
{{- define "bookstack.modeUnchanged" -}}
{{- $deploy := lookup "apps/v1" "Deployment" .Release.Namespace (printf "%s-bookstack" .Release.Name) -}}
{{- if $deploy -}}
{{- $wasSso := false -}}
{{- range $deploy.spec.template.spec.containers -}}
{{- range .env -}}
{{- if and (eq .name "AUTH_METHOD") (eq (.value | default "") "oidc") -}}{{- $wasSso = true -}}{{- end -}}
{{- end -}}
{{- end -}}
{{- $isSso := not (empty (include "bookstack.sso" .)) -}}
{{- if and $wasSso (not $isSso) -}}
{{- fail "bookstack: this wiki was installed with Sign in with Freepod, which cannot be turned off: its accounts have no passwords" -}}
{{- else if and $isSso (not $wasSso) -}}
{{- fail "bookstack: this wiki was installed with its own accounts, so Sign in with Freepod cannot be turned on: they could not sign in with it" -}}
{{- end -}}
{{- end -}}
{{- end -}}
