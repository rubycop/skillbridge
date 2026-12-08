from datetime import date

from sqlmodel import Session, SQLModel, create_engine

from bridge import db, services
from bridge.models import (
    ChatRole,
    Completion,
    Profile,
    ProfileIn,
    ProfileSkill,
    SkillLevel,
    TutorMessage,
)
from bridge.planner import GoalKind


def test_create_tables_drops_legacy_years_and_preserves_other_data(monkeypatch):
    engine = create_engine("sqlite://")
    monkeypatch.setattr(db, "engine", engine)
    SQLModel.metadata.create_all(engine)
    with engine.begin() as connection:
        # Match the old NOT NULL column without a server default.
        connection.exec_driver_sql("ALTER TABLE profileskill ADD COLUMN years FLOAT NOT NULL")
    with Session(engine) as session:
        profile = Profile(
            name="Existing",
            goal_kind=GoalKind.STACK,
            goal_value="React.js",
            added=[13],
            removed=[9],
            order=[13],
        )
        profile.completions = [Completion(lesson_key="13:1", completed_on=date(2026, 12, 1))]
        session.add(profile)
        session.commit()
        profile_id = profile.id
    with engine.begin() as connection:
        connection.exec_driver_sql(
            "INSERT INTO profileskill (profile_id, skill_id, level, years) VALUES (?, 10, 4, 3)",
            (profile_id,),
        )

    db.create_tables()
    db.create_tables()  # A second startup must be safe.

    with engine.connect() as connection:
        columns = connection.exec_driver_sql("PRAGMA table_info(profileskill)")
        assert {column[1] for column in columns} == {"profile_id", "skill_id", "level"}
    with Session(engine) as session:
        old = session.get(Profile, profile_id)
        assert (old.name, old.goal_kind, old.goal_value) == (
            "Existing",
            GoalKind.STACK,
            "React.js",
        )
        assert (old.added, old.removed, old.order) == ([13], [9], [13])
        assert [(skill.skill_id, skill.level) for skill in old.skills] == [(10, 4)]
        assert [(item.lesson_key, item.completed_on) for item in old.completions] == [
            ("13:1", date(2026, 12, 1))
        ]
        new = services.create_profile(
            session,
            ProfileIn(
                name="New",
                goal_kind=GoalKind.STACK,
                goal_value="React.js",
                skills=[SkillLevel(skill_id=7, level=3)],
            ),
        )
        assert new.id != profile_id
        assert session.get(ProfileSkill, (new.id, 7)).level == 3
    engine.dispose()


def test_create_tables_initializes_an_empty_database(monkeypatch):
    engine = create_engine("sqlite://")
    monkeypatch.setattr(db, "engine", engine)
    db.create_tables()
    db.create_tables()
    with engine.connect() as connection:
        columns = connection.exec_driver_sql("PRAGMA table_info(profileskill)")
        assert {column[1] for column in columns} == {"profile_id", "skill_id", "level"}
    engine.dispose()


def test_create_tables_adds_chat_to_an_existing_database(monkeypatch):
    engine = create_engine("sqlite://")
    monkeypatch.setattr(db, "engine", engine)
    SQLModel.metadata.create_all(engine, tables=[Profile.__table__])
    with Session(engine) as session:
        profile = Profile(name="Existing", goal_kind=GoalKind.STACK, goal_value="Docker")
        session.add(profile)
        session.commit()
        profile_id = profile.id
    db.create_tables()
    db.create_tables()
    with Session(engine) as session:
        session.add(TutorMessage(profile_id=profile_id, role=ChatRole.USER, text="Docker first"))
        session.commit()
        profile = session.get(Profile, profile_id)
        assert profile.name == "Existing"
        assert profile.tutor_messages[0].text == "Docker first"
    engine.dispose()


def test_create_tables_adds_adjustments_without_losing_chat(monkeypatch):
    engine = create_engine("sqlite://")
    monkeypatch.setattr(db, "engine", engine)
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        profile = services.create_profile(
            session, ProfileIn(name="Existing", goal_kind=GoalKind.STACK, goal_value="Docker")
        )
        profile_id = profile.id
        session.add(TutorMessage(profile_id=profile_id, role=ChatRole.TUTOR, text="Old reply"))
        session.commit()
    with engine.begin() as connection:
        connection.exec_driver_sql("ALTER TABLE tutormessage DROP COLUMN adjustments")
    db.create_tables()
    db.create_tables()
    with Session(engine) as session:
        profile = session.get(Profile, profile_id)
        assert profile.tutor_messages[0].text == "Old reply"
        assert profile.tutor_messages[0].adjustments == {}
        session.add(
            TutorMessage(
                profile_id=profile_id,
                role=ChatRole.TUTOR,
                text="New reply",
                adjustments={"add": [13]},
            )
        )
        session.commit()
        session.refresh(profile)
        assert profile.tutor_messages[-1].adjustments == {"add": [13]}
    engine.dispose()
