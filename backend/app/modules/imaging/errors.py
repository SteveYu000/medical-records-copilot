# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""Typed imaging failures so the HTTP layer can map them to the right status."""


class ImagingUnavailable(RuntimeError):
    """Provider missing, unreachable, timed out, rate limited or rejected credentials."""


class ImagingRejected(ValueError):
    """The uploaded bytes are not a supported medical image."""


class ImagingInvalid(RuntimeError):
    """The vision model returned an empty, refused or unparseable report."""

