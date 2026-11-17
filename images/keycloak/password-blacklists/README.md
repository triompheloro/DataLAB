# Common-password list

`common-passwords.txt` is the list of common passwords the realm's password policy refuses
(`FR-WS-002`; authentication.md, "Identity server settings"). The identity server compares
passwords with it case-insensitively.

- **Source:** SecLists, `Passwords/Common-Credentials/xato-net-10-million-passwords-100000.txt`
  (<https://github.com/danielmiessler/SecLists>), unchanged.
- **Licence:** MIT, copyright (c) 2018 Daniel Miessler.
- **Entries:** 100,000, one per line.
- **SHA-256:** `1472aafa2561df5e3293aee252aee3ca660c12b399a283cf808bb01b39be388b`.

Replacing the list is a reviewed change that updates this file.
