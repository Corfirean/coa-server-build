---
area: build
type: added
audience: maintainers
title: preview-modules-linux builds the preview modules against the Linux core
---
New preview-modules-linux workflow: the Manager's own build code compiles Companions, Content Scaling and SQUID with Dungeon Clear against a Linux core + SDK pair, at the stable lock's commits. The Linux worldserver then loads them with --plugins-check.
