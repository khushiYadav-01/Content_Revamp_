import asyncio, sys
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv()
from app.db.postgres import db, connect_db, close_db

async def test():
    await connect_db()
    try:
        await db.execute('INSERT INTO feedback_logs (transcript_snippet, shown_concept_id, was_correct) VALUES (:t, :c, :w)', {'t': 'test', 'c': 'cid', 'w': True})
        print('OK')
    except Exception as e:
        print('ERR:', type(e).__name__, str(e)[:200])
    finally:
        await close_db()

asyncio.run(test())
