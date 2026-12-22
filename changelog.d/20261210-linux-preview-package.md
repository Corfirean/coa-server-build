---
area: build
type: added
audience: maintainers
title: preview-package-linux builds a signed Linux Modules Preview server
---
New preview-package-linux workflow: Linux stable build of the stable lock's commits, unpublished, plus the Linux plugin host. Derived with the preview key into preview-linux-server-<v> and the preview-linux pointer. Publishing needs the pinned builder image.
