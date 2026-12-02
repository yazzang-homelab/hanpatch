"""Game Boy Advance format readers.

Modules here parse structures out of a raw `.gba` image. Nothing in this
package writes a ROM to disk; callers get byte spans back and decide where
they go. ROM images and extracted corpora live outside the repository.
"""
