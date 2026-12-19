import pandas as pd
import io
import os
import sys
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

# Add backend to path
sys.path.append(os.path.join(os.getcwd(), "mean-reversion-bot", "backend"))

from app.database.session import AsyncSessionLocal
from app.cross_asset_macro.models.models import MacroEvent, MacroObservation

def import_csv(file_path):
    # This is a bit tricky because AsyncSessionLocal is for async usage.
    # For a simple script, we might need a sync engine.
    from sqlalchemy import create_engine
    from app.config import settings
    engine = create_engine(settings.DATABASE_URL.replace("sqlite+aiosqlite", "sqlite"))
    from app.cross_asset_macro.models.models import Base
    Base.metadata.create_all(bind=engine)
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    db = SessionLocal()
    try:
        df = pd.read_csv(file_path)
        imported_count = 0
        for _, row in df.iterrows():
            # Find or create Event
            event = db.query(MacroEvent).filter(
                MacroEvent.name == row['name'],
                MacroEvent.country == row.get('country', 'USA')
            ).first()
            
            if not event:
                event = MacroEvent(
                    name=row['name'],
                    country=row.get('country', 'USA'),
                    currency=row.get('currency', 'USD'),
                    category=row.get('category', 'Economic')
                )
                db.add(event)
                db.flush()

            # Parse date
            try:
                rd = pd.to_datetime(row['release_date'])
                if rd.tzinfo is None:
                    rd = rd.tz_localize('UTC')
                else:
                    rd = rd.tz_convert('UTC')
                rd_naive = rd.replace(tzinfo=None)
            except Exception as e:
                print(f"Date error: {e}")
                continue

            # Check for duplicates
            existing = db.query(MacroObservation).filter(
                MacroObservation.event_id == event.id,
                MacroObservation.release_date == rd_naive
            ).first()
            
            if existing:
                continue

            # Calculate surprise
            actual = float(row['actual']) if pd.notnull(row.get('actual')) else None
            forecast = float(row['forecast']) if pd.notnull(row.get('forecast')) else None
            surprise = None
            if actual is not None and forecast is not None:
                surprise = actual - forecast

            obs = MacroObservation(
                event_id=event.id,
                release_date=rd_naive,
                actual=actual,
                forecast=forecast,
                previous=float(row['previous']) if pd.notnull(row.get('previous')) else None,
                surprise=surprise
            )
            db.add(obs)
            imported_count += 1

        db.commit()
        print(f"Imported {imported_count} observations. Event ID: {event.id}")
        return event.id
    finally:
        db.close()

if __name__ == "__main__":
    import sys
    path = sys.argv[1] if len(sys.argv) > 1 else "cpi_history_verified.csv"
    import_csv(path)
