package trivy

import rego.v1

default ignore := false

# Kernel headers: a container runs on the host's kernel, never this package's.
ignore if input.PkgName == "linux-libc-dev"
