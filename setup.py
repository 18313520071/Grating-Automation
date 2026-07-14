"""Packaging setup for grating-automation."""
from setuptools import find_packages, setup

setup(
    name="grating-automation",
    version="1.0.0",
    description="LCD 柱镜光栅自动化设计工具 — AI Agent + MCP Server",
    packages=find_packages(include=["grating_automation", "grating_automation.*"]),
    python_requires=">=3.10",
    install_requires=[
        "pythonnet>=3.0.0",
        "mcp>=1.0.0",
    ],
    entry_points={
        "console_scripts": [
            "grating-mcp = grating_automation.mcp_server:main",
        ],
    },
)
