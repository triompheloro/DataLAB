# SPDX-License-Identifier: AGPL-3.0-or-later
"""The file parser that runs inside the parser sandbox (NFR-SEC-009, T-SBX-08).

It reads one raw file from a read-only input, and writes Parquet and a report to its output. It
holds no credential, opens no connection and reads no other file. Everything it is given is
hostile: the file, and the user's overrides.
"""
