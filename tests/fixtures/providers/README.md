# Mock provider responses (FIXTURE)

Offline stand-ins for the providers chosen in decision 0001, used by tests and loaded by
`comic-spy seed` (each registered as a shared asset with its checksum):

| File | Provider |
| --- | --- |
| `anthropic_messages_research.json` | Claude (Agents 1–2), a `needs_research` brief |
| `firecrawl_search.json` | Firecrawl search for deep-research |
| `image_generation_google.json`, `image_generation_openai.json` | Illustration bake-off |
| `voicestudio_speech.json` | Voice Studio `/v1/audio/speech` (body: `../narration/fixture_test_narration.wav`) |

Every file says FIXTURE. None of it is research. The response shapes approximate each API and
must be checked against current provider docs when the live adapters are built (Milestone 3).
