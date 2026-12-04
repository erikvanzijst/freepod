{{/*
Common labels applied to every object this chart owns. Kept deliberately small;
per-component identity lives in the app.kubernetes.io/name of each workload.
*/}}
{{- define "photoprism.labels" -}}
app.kubernetes.io/instance: {{ .Release.Name }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
app.kubernetes.io/part-of: photoprism
helm.sh/chart: {{ printf "%s-%s" .Chart.Name .Chart.Version | quote }}
{{- end -}}

{{/*
Selector labels for a named component (photoprism / mariadb). Used for both the
Deployment selector and its Service.
*/}}
{{- define "photoprism.componentSelector" -}}
app.kubernetes.io/name: {{ .name }}
app.kubernetes.io/instance: {{ .root.Release.Name }}
{{- end -}}

{{/*
Resolved image tag: explicit image.tag wins, otherwise the chart appVersion.
`toString` because upstream versions are six-digit dates -- an unquoted tag in
a values file arrives here as an integer.
*/}}
{{- define "photoprism.appTag" -}}
{{- .Values.image.tag | default .Chart.AppVersion | toString -}}
{{- end -}}

{{/*
A bundled-database credential: generated once, then stable across upgrades.
  1. reuse the value already in the <release>-db Secret if present, so a helm
     upgrade never rotates a credential the data directory was seeded with;
  2. else honour an explicit value from values;
  3. else generate a fresh randAlphaNum.
lookup returns empty under `helm template`/`--dry-run`, so a dry run renders a
throwaway value; the reconciler always performs real installs.
*/}}
{{- define "photoprism.dbSecretValue" -}}
{{- $existing := lookup "v1" "Secret" .root.Release.Namespace (printf "%s-db" .root.Release.Name) -}}
{{- $data := dict -}}
{{- if $existing }}{{- $data = $existing.data -}}{{- end -}}
{{- if hasKey $data .key -}}
{{- index $data .key | b64dec -}}
{{- else if .value -}}
{{- .value -}}
{{- else -}}
{{- randAlphaNum 24 -}}
{{- end -}}
{{- end -}}

{{/*
The first-start admin password, held in its own Secret for the same reason:
PhotoPrism applies it when the account is created and ignores it afterwards, so
a value that changed between releases would be a password nobody holds.
*/}}
{{- define "photoprism.adminPassword" -}}
{{- $existing := lookup "v1" "Secret" .Release.Namespace (printf "%s-admin" .Release.Name) -}}
{{- $data := dict -}}
{{- if $existing }}{{- $data = $existing.data -}}{{- end -}}
{{- if hasKey $data "PHOTOPRISM_ADMIN_PASSWORD" -}}
{{- index $data "PHOTOPRISM_ADMIN_PASSWORD" | b64dec -}}
{{- else if .Values.admin.password -}}
{{- .Values.admin.password -}}
{{- else -}}
{{- randAlphaNum 20 -}}
{{- end -}}
{{- end -}}

{{- define "photoprism.podLabels" -}}
{{- with .Values.caelus.releaseId -}}
caelus.dev/release-id: {{ . | quote }}
{{- end -}}
{{- end -}}

{{/*
Non-empty when the deployment signs people in with Freepod: `auth.enabled` with
`auth.protocol: oidc`, the only protocol this chart speaks.
*/}}
{{- define "photoprism.sso" -}}
{{- if and .Values.auth.enabled (eq (.Values.auth.protocol | default "header") "oidc") -}}true{{- end -}}
{{- end -}}

{{/*
Fails the render when SSO is on without what it needs: the access list, so that
only people the owner named reach PhotoPrism; the reconciler's OIDC client; and
the owner's subject, the only key PhotoPrism finds a Freepod sign-in's account
by.
*/}}
{{- define "photoprism.ssoRequired" -}}
{{- if include "photoprism.sso" . -}}
{{- if ne (.Values.auth.access | default "anyone") "listed" -}}
{{- fail "photoprism: auth.protocol oidc needs auth.access listed" -}}
{{- end -}}
{{- $oidc := .Values.caelus.oidc | default dict -}}
{{- $_ := required "photoprism: auth.enabled with auth.protocol oidc needs caelus.oidc.issuer, which the Caelus reconciler injects" $oidc.issuer -}}
{{- $_ = required "photoprism: auth.enabled with auth.protocol oidc needs caelus.oidc.clientId, which the Caelus reconciler injects" $oidc.clientId -}}
{{- $_ = required "photoprism: auth.enabled with auth.protocol oidc needs caelus.oidc.secretName, which the Caelus reconciler injects" $oidc.secretName -}}
{{- $_ = required "photoprism: auth.enabled with auth.protocol oidc needs caelus.owner.subject, the owner's account at the provider" (.Values.caelus.owner | default dict).subject -}}
{{- end -}}
{{- end -}}

{{/*
Fails an upgrade that switches sign-in. PhotoPrism finds a Freepod sign-in's
account by its subject alone, which a password account lacks, and the owner's
Freepod account has no password anyone knows. A release's mode is whether its
Deployment sets PHOTOPRISM_OIDC_URI. lookup is empty under `helm template`,
where the check does nothing.
*/}}
{{- define "photoprism.modeUnchanged" -}}
{{- $deploy := lookup "apps/v1" "Deployment" .Release.Namespace (printf "%s-photoprism" .Release.Name) -}}
{{- if $deploy -}}
{{- $wasSso := false -}}
{{- range $deploy.spec.template.spec.containers -}}
{{- range .env -}}
{{- if eq .name "PHOTOPRISM_OIDC_URI" -}}{{- $wasSso = true -}}{{- end -}}
{{- end -}}
{{- end -}}
{{- $isSso := not (empty (include "photoprism.sso" .)) -}}
{{- if and $wasSso (not $isSso) -}}
{{- fail "photoprism: this library was installed with Sign in with Freepod, which cannot be turned off: its owner has no password" -}}
{{- else if and $isSso (not $wasSso) -}}
{{- fail "photoprism: this library was installed with its own accounts, so Sign in with Freepod cannot be turned on: they could not sign in with it" -}}
{{- end -}}
{{- end -}}
{{- end -}}

{{/*
The owner's username. With SSO it is the owner's Freepod handle, which is also
what PhotoPrism names an account after when it reads `preferred_username`.
*/}}
{{- define "photoprism.ownerUsername" -}}
{{- if include "photoprism.sso" . -}}
{{- (.Values.caelus.owner | default dict).handle | default .Values.admin.username -}}
{{- else -}}
{{- .Values.admin.username -}}
{{- end -}}
{{- end -}}

{{- define "photoprism.databaseEnv" -}}
- name: PHOTOPRISM_DATABASE_DRIVER
  value: "mysql"
- name: PHOTOPRISM_DATABASE_SERVER
  value: {{ printf "%s-mariadb:3306" .Release.Name | quote }}
{{- end -}}
