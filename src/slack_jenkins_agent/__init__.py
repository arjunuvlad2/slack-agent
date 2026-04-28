"""Slack -> AI Agent -> Jenkins.

A production-grade trigger-action agent. Listens for build tags in Slack
messages (or slash commands), extracts the tag with an LLM, validates against
an allow-list, and triggers a Jenkins job — with audit logging and rate limiting.

Author: Arjun
"""

__version__ = "0.1.0"
__author__ = "Arjun"
