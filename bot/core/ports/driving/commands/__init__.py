"""Commands: driving ports for the use cases that change something.

A command changes Discord or the database, and returns at most what the
caller needs to reply or to carry on: CreateChannel returns the new channel's
ID and setup deadline, StartConversation what the conversation panel shows,
ExtendConversation the new deadline, and HandleDeadline what to do next.
"""
