"""DriveShift - keep your system drive healthy by relocating heavy folders.

DriveShift moves large developer and tool folders (package caches, SDKs,
shader caches, ...) to another drive and leaves a directory junction at the
original path, so every program keeps working while its data now lives on
the new drive.
"""

__version__ = "1.0.0"
APP_NAME = "DriveShift"
