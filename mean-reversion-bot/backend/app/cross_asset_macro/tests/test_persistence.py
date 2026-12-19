import os
import sys
import pytest
from datetime import datetime
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

# Add backend to path
sys.path.append(os.path.join(os.getcwd(), "mean-reversion-bot", "backend"))

from app.cross_asset_macro.models.models import Base, MacroResearchRun, MacroResearchResult, MacroResearchObservation
from app.cross_asset_macro.research.research_runner import ResearchRunner

@pytest.fixture
def db_session():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    session = Session()
    yield session
    session.close()

def test_research_run_creation(db_session):
    runner = ResearchRunner(db_session)
    run = runner.create_research_run(
        title="Test Run",
        research_type="Event Study",
        parameters={"test": 123}
    )
    
    assert run.id is not None
    assert run.title == "Test Run"
    assert run.status == "PENDING"
    assert run.parameters == {"test": 123}

def test_persistence_integrity(db_session):
    # Manually create a run with results and observations
    run = MacroResearchRun(
        title="Persistence Test",
        research_type="Test",
        parameters={},
        status="COMPLETED"
    )
    db_session.add(run)
    db_session.commit()
    
    result = MacroResearchResult(
        run_id=run.id,
        research_name="Test Result",
        instrument="TEST",
        methodology="Test",
        parameters={},
        results_json={"val": 1}
    )
    db_session.add(result)
    
    obs = MacroResearchObservation(
        run_id=run.id,
        observation_id=1,
        instrument="TEST",
        surprise=0.5,
        is_excluded=False
    )
    db_session.add(obs)
    db_session.commit()
    
    # Retrieve and check
    retrieved_run = db_session.query(MacroResearchRun).filter_by(id=run.id).first()
    assert len(retrieved_run.results) == 1
    assert len(retrieved_run.detailed_observations) == 1
    assert retrieved_run.results[0].results_json == {"val": 1}
