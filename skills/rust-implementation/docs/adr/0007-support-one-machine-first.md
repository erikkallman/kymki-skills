# Support agents on one machine first

The first version supports a Local Agent Group: the Coordinator, Workers,
Coordination Database, Worker Copies, and Main Working Directory all live on one
machine. Supporting agents on multiple machines would require a network service,
remote change transport, and distributed failure handling instead of a small
SQLite tool. The local limit keeps the first system understandable while leaving
remote coordination as a separate future design.
