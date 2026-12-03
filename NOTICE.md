# Notices

## Interoperability statement

Cricut Ink is independent software for driving a Cricut Explore Air 2 that its
owner already has. It is **not affiliated with, authorised, or endorsed by
Cricut, Inc.** "Cricut", "Explore", "Design Space" and related marks belong to
their owner and are used here only to describe compatibility.

No Cricut software is bundled, required at runtime, or redistributed. The
communication protocol was understood by inspecting the installed Design Space
application and by observing a machine the owner owns, for the purpose of
making that hardware work with independent software. In the United States this
kind of reverse engineering for interoperability is generally recognised
(e.g. 17 U.S.C. §1201(f)). This is not legal advice.

## Machine key material

The Explore Air 2 authenticates motion commands with an AES session key. That
key is returned by the machine encrypted under a per-machine-type key (KEK),
which is derived from a 64-byte value that originates inside Cricut's software.

The 64-byte base buffer shipped in `cricut_link/protocol.py` was published by
the [OpenCutter](https://github.com/jpechart/opencutter) project (MIT), which
recovered it for the same interoperability purpose. It is kept here so the
tool works out of the box. You can override it with the environment variable
`CRICUT_BASE_BUFFER_HELIUM2` (128 hex characters) if you extract the value from
your own Design Space installation.

## Third-party code

* Protocol knowledge and the base buffer: OpenCutter (MIT).
* AES: a small original implementation, verified against the FIPS-197 vector.
* No third-party Python packages are required or vendored.
