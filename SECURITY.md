# Security Policy

## Security Architecture (v1.0.0)

- **Sandboxed Rendering**: Templates render inside Jinja2 `ImmutableSandboxedEnvironment` with `StrictUndefined` and an enforced output byte cap.
- **Path Containment**: Every output path and archive member is validated via `safe_resolve_under` to block `..` traversal, absolute paths, NUL bytes, and symlink escapes.
- **Archive Safety**: Zip and tar extraction rejects symlinks, hardlinks, device nodes, excessive file counts, and uncompressed size bombs.
- **Manifest Verification**: `bldrx manifest verify` checks SHA-256 digests and optional HMAC-SHA256 signatures using constant-time `hmac.compare_digest` and flags missing, modified, and extra files.
- **Opt-In Plugins**: Plugins never auto-load; execution requires `BLDRX_ENABLE_PLUGINS=1` and an explicit SHA-256 match in `.bldrx.toml` `[plugins.allow]`.

## Reporting a Vulnerability

Please report security issues privately via GitHub Security Advisories on `VoxDroid/bldrx`.
