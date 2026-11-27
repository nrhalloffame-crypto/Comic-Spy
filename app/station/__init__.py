"""Production Station: the local web app for running Comic Spy (`comic-spy station run`).

Nine tabs: one per agent (1-6), a Claude chat that reads and advises, Approvals, and History. The station
connects to the database with the editor's own login, so every approval and note records who acted, and it
holds no provider keys except ANTHROPIC_API_KEY for the chat. Work that needs the Vertex key (drawing panel
images) is handed to the render service through station_tasks (migration 0024).
"""
