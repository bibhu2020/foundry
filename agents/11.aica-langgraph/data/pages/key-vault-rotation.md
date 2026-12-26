url: https://azure.microsoft.com/samples/key-vault-rotation

# Rotate secrets in Key Vault

*Made-up sample page for testing AICA. Not official Microsoft information.*

- Key Vault can send an event 30 days before a secret expires.
- Keys can be rotated automatically with a rotation policy. Secrets need a function that creates the new value.
- Older versions of a secret stay available until you disable them.
- Apps that read a secret without a version always get the newest one.
- A deleted secret can be recovered for 90 days if soft delete is on.
