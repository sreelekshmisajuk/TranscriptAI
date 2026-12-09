"""Check live-model access without recording audio or printing credentials."""
import asyncio
import os
import sys
from pathlib import Path
from dotenv import load_dotenv
from gemini_live import open_session

load_dotenv(Path(__file__).parent / '.env')


async def main():
    try:
        connection = await open_session(os.getenv('GEMINI_API_KEY', ''),
                                        os.getenv('GEMINI_MODEL', 'gemini-3.5-transcribe-live'), 'auto')
        await connection.close()
        print('Gemini Live setup accepted. Key and model access verified. No audio sent.')
        return 0
    except Exception as error:
        status = getattr(getattr(error, 'response', None), 'status_code', None)
        print('Gemini Live setup failed:', type(error).__name__, 'HTTP status:', status)
        # A server close reason can contain useful status details, but do not
        # print arbitrary provider text, URLs or credentials.
        received = getattr(error, 'rcvd', None)
        if received:
            print('WebSocket close code:', received.code)
        print('Check key validity, model access, quota and network. No audio sent.')
        return 1


if __name__ == '__main__':
    sys.exit(asyncio.run(main()))
