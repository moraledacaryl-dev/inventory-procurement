import importlib.util
from pathlib import Path
import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations

def run_migration(connection,filename):
    path=Path(__file__).resolve().parent.parent/"alembic"/"versions"/filename
    spec=importlib.util.spec_from_file_location(filename,path);module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    module.context=type("Online",(),{"is_offline_mode":staticmethod(lambda:False)})
    module.op=Operations(MigrationContext.configure(connection))
    return module

def test_room_usage_config_downgrade_refuses_owner_calibration_and_empty_succeeds():
    engine=sa.create_engine("sqlite:///:memory:")
    with engine.begin() as c:
        c.execute(sa.text("CREATE TABLE locations(id VARCHAR(36) PRIMARY KEY)"));c.execute(sa.text("CREATE TABLE users(id VARCHAR(36) PRIMARY KEY)"))
        config=run_migration(c,"0039_room_usage_config.py");config.upgrade()
        c.execute(sa.text("INSERT INTO room_usage_configurations(revision,enabled,location_id,item_ids,authorized_by,created_at) VALUES (1,1,'hk','[]','owner',CURRENT_TIMESTAMP)"))
        with pytest.raises(RuntimeError,match="room_usage_configurations"):config.downgrade()
        assert c.scalar(sa.text("SELECT count(*) FROM room_usage_configurations"))==1
        c.execute(sa.text("DELETE FROM room_usage_configurations"));config.downgrade()
        assert "room_usage_configurations" not in sa.inspect(c).get_table_names()
