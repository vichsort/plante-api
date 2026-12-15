"""
The backup container (`backup/`) against a real Postgres and a real S3 server: what it saves has to
come back. Nothing here uses the app; the scripts run as they do in production.
"""
import os
import time
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import docker
import pytest
from docker.errors import DockerException, ImageNotFound
from docker.models.containers import Container
from docker.models.networks import Network

_CONTEXT = Path(__file__).parents[2] / "backup"
_IMAGE = "plante-backup:test"
_KEY_ID, _SECRET = "test-key-id", "test-secret"
_DB_PASSWORD = "test-password"
# As the storage names them; the second has a character outside ASCII
PHOTO = "identifications/5f0c/monstera_deliciosa/a.jpg"
HYBRID = "training/identifications/citrus_×_limon/b.jpg"


@dataclass
class Result:
    status: int
    output: str


@dataclass
class Stack:
    """One test's own database, buckets and photo folder, on the shared containers."""
    client: docker.DockerClient
    network: Network
    db: Container
    s3: Container
    pings: Container
    recipient: str
    key_file: Path
    images: Path
    name: str

    def run(self, *command: str, images: str | None = None, **env: str) -> Result:
        variables = {
            "PGHOST": "db",
            "PGUSER": "postgres",
            "PGPASSWORD": _DB_PASSWORD,
            "PGDATABASE": self.name,
            "BACKUP_R2_ENDPOINT": "http://s3:9000",
            "BACKUP_R2_BUCKET": self.name,
            "BACKUP_R2_KEY_ID": _KEY_ID,
            "BACKUP_R2_SECRET": _SECRET,
            "BACKUP_AGE_RECIPIENT": self.recipient,
            **env,
        }
        restoring = command[0] == "restore.sh"
        container = self.client.containers.run(
            _IMAGE,
            list(command),
            environment=variables,
            network=self.network.name,
            user="root" if restoring else None,
            volumes={
                images or str(self.images): {"bind": "/images", "mode": "rw" if restoring else "ro"},
                str(self.key_file): {"bind": "/key.txt", "mode": "ro"},
            },
            detach=True,
        )
        try:
            status = container.wait(timeout=90)["StatusCode"]
            return Result(status, container.logs().decode())
        finally:
            container.remove(force=True)

    def backup(self, **env: str) -> Result:
        return self.run("backup.sh", **env)

    def restore(self, **env: str) -> Result:
        return self.run("restore.sh", "/key.txt", **env)

    def sql(self, statement: str, database: str | None = None) -> str:
        status, output = self.db.exec_run(
            ["psql", "-U", "postgres", "-d", database or self.name, "-v", "ON_ERROR_STOP=1", "-Atc", statement],
        )
        assert status == 0, output.decode()
        return output.decode().strip()

    def add_photo(self, key: str, content: bytes, age_minutes: int = 60) -> None:
        path = self.images / key
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        written = time.time() - age_minutes * 60
        os.utime(path, (written, written))

    def put_object(self, key: str, content: str = "old", bucket: str | None = None) -> None:
        path = f"/tmp/s3/{bucket or self.name}/{key}"
        script = 'mkdir -p "$(dirname "$1")" && printf %s "$2" > "$1"'
        status, output = self.s3.exec_run(["bash", "-c", script, "-", path, content])
        assert status == 0, output.decode()

    def objects(self) -> list[str]:
        _, output = self.s3.exec_run(["find", f"/tmp/s3/{self.name}", "-type", "f"])
        return sorted(line.removeprefix(f"/tmp/s3/{self.name}/") for line in output.decode().splitlines())

    def read_object(self, key: str) -> bytes:
        return self.s3.exec_run(["cat", f"/tmp/s3/{self.name}/{key}"]).output


@pytest.fixture(scope="module")
def shared() -> Iterator[tuple[docker.DockerClient, Network, Container, Container, Container]]:
    try:
        client = docker.from_env()
        client.ping()
    except DockerException as exc:
        if os.environ.get("CI"):
            raise
        pytest.skip(f"Docker unavailable: {exc}")
    client.images.build(path=str(_CONTEXT), tag=_IMAGE, rm=True)
    network = client.networks.create(f"plante-backup-{uuid4().hex[:8]}")
    containers: list[Container] = []

    def start(image: str, alias: str, command: list[str] | None = None, **env: str) -> Container:
        try:
            client.images.get(image)
        except ImageNotFound:
            client.images.pull(image)
        container = client.containers.create(image, command, environment=env)
        containers.append(container)
        network.connect(container, aliases=[alias])
        container.start()
        return container

    try:
        db = start("postgres:16-alpine", "db", POSTGRES_PASSWORD=_DB_PASSWORD)
        s3 = start(_IMAGE, "s3", [
            "bash", "-c",
            f"mkdir -p /tmp/s3 && exec rclone serve s3 --dir-cache-time 1ms --addr :9000 --auth-key {_KEY_ID},{_SECRET} /tmp/s3",
        ])
        pings = start("python:3.12-slim", "pings", ["python", "-u", "-m", "http.server", "8080"])
        # Over TCP: while it initializes, Postgres answers only on the socket
        for _ in range(60):
            if db.exec_run(["pg_isready", "-h", "127.0.0.1", "-U", "postgres"]).exit_code == 0:
                break
            time.sleep(0.5)
        yield client, network, db, s3, pings
    finally:
        for container in containers:
            container.remove(force=True, v=True)
        network.remove()


@pytest.fixture
def stack(shared: tuple[docker.DockerClient, Network, Container, Container, Container], tmp_path: Path) -> Stack:
    client, network, db, s3, pings = shared
    name = f"t{uuid4().hex[:10]}"
    key = client.containers.run(_IMAGE, ["age-keygen"], remove=True, stderr=False).decode()
    key_file = tmp_path / "key.txt"
    key_file.write_text(key)
    recipient = next(line for line in key.splitlines() if "public key" in line).split(": ")[1]
    images = tmp_path / "images"
    images.mkdir(mode=0o755)
    result = Stack(client, network, db, s3, pings, recipient, key_file, images, name)
    result.sql(f"CREATE DATABASE {name}", database="postgres")
    result.sql("CREATE TABLE users (email text); INSERT INTO users VALUES ('ana@example.com')")
    s3.exec_run(["mkdir", "-p", f"/tmp/s3/{name}"])
    return result


def test_what_is_saved_comes_back(stack: Stack) -> None:
    # Arrange
    stack.add_photo(PHOTO, b"monstera")
    stack.add_photo(HYBRID, b"lemon")
    saved = stack.backup()
    assert saved.status == 0, saved.output

    # Act: the disk died; a new server has an empty database and an empty folder
    stack.sql("DROP TABLE users")
    for photo in stack.images.rglob("*.jpg"):
        photo.unlink()
    restored = stack.restore()

    # Assert
    assert restored.status == 0, restored.output
    assert stack.sql("SELECT email FROM users") == "ana@example.com"
    assert (stack.images / PHOTO).read_bytes() == b"monstera"
    assert (stack.images / HYBRID).read_bytes() == b"lemon"
    # Whoever owns the folder (the app's user) owns what came back
    assert (stack.images / PHOTO).stat().st_uid == stack.images.stat().st_uid


def test_a_new_volume_comes_back_belonging_to_the_app(stack: Stack) -> None:
    # Docker creates it for root, and the app (another user) could not save photos anymore
    stack.add_photo(PHOTO, b"monstera")
    stack.backup()
    stack.sql("DROP TABLE users")
    volume = stack.client.volumes.create()

    try:
        restored = stack.run("restore.sh", "/key.txt", images=volume.name, IMAGES_OWNER="10001:10001")
        owners = stack.client.containers.run(
            _IMAGE, ["find", "/images", "-exec", "stat", "-c", "%u:%g", "{}", "+"],
            volumes={volume.name: {"bind": "/images", "mode": "ro"}}, remove=True,
        )
    finally:
        volume.remove(force=True)

    assert restored.status == 0, restored.output
    assert set(owners.decode().split()) == {"10001:10001"}


def test_everything_in_the_bucket_is_encrypted(stack: Stack) -> None:
    stack.add_photo(PHOTO, b"monstera")

    assert stack.backup().status == 0

    objects = stack.objects()
    assert len(objects) == 2
    for key in objects:
        assert key.endswith(".age")
        assert stack.read_object(key).startswith(b"age-encryption.org/")


def test_a_second_run_sends_only_the_new_photos(stack: Stack) -> None:
    stack.add_photo(PHOTO, b"monstera")
    stack.backup()
    before = stack.read_object(f"photos/{PHOTO}.age")
    stack.add_photo(HYBRID, b"lemon")

    result = stack.backup()

    assert "photos: 1 new, 0 removed" in result.output
    # age never encrypts twice to the same bytes: the same ones mean it was not sent again
    assert stack.read_object(f"photos/{PHOTO}.age") == before
    assert f"photos/{HYBRID}.age" in stack.objects()


def test_a_photo_removed_from_the_app_leaves_the_backup_after_thirty_days(stack: Stack) -> None:
    # Arrange: one removed now, and leftovers on both sides of the 30 days
    today = datetime.now(UTC)
    old, recent = today - timedelta(days=31), today - timedelta(days=29)
    stack.add_photo(PHOTO, b"monstera")
    stack.add_photo(HYBRID, b"lemon")
    stack.backup()
    for day in (old, recent):
        stack.put_object(f"db/{day:%Y-%m-%dT%H%M%SZ}.dump.age")
        stack.put_object(f"deleted/{day:%Y-%m-%d}/photos/x.jpg.age")
    (stack.images / PHOTO).unlink()

    # Act
    result = stack.backup()

    # Assert
    assert result.status == 0, result.output
    objects = stack.objects()
    assert f"photos/{PHOTO}.age" not in objects
    assert f"deleted/{today:%Y-%m-%d}/photos/{PHOTO}.age" in objects
    assert f"photos/{HYBRID}.age" in objects
    assert f"deleted/{recent:%Y-%m-%d}/photos/x.jpg.age" in objects
    assert f"db/{recent:%Y-%m-%dT%H%M%SZ}.dump.age" in objects
    assert not [key for key in objects if f"{old:%Y-%m-%d}" in key]


def test_an_empty_photo_folder_does_not_empty_the_backup(stack: Stack) -> None:
    # A volume that failed to mount looks like every photo was deleted
    stack.add_photo(PHOTO, b"monstera")
    stack.backup()
    (stack.images / PHOTO).unlink()

    result = stack.backup()

    assert result.status != 0
    assert "no photos" in result.output
    assert f"photos/{PHOTO}.age" in stack.objects()
    # The database was still saved
    assert len([key for key in stack.objects() if key.startswith("db/")]) == 2


def test_a_photo_still_being_written_waits_for_the_next_run(stack: Stack) -> None:
    stack.add_photo(PHOTO, b"monstera")
    stack.add_photo(HYBRID, b"lem", age_minutes=0)

    assert stack.backup().status == 0

    assert f"photos/{PHOTO}.age" in stack.objects()
    assert f"photos/{HYBRID}.age" not in stack.objects()


def test_photos_kept_in_a_bucket_are_saved_too(stack: Stack) -> None:
    app_bucket = f"{stack.name}-app"
    stack.put_object(PHOTO, "monstera", bucket=app_bucket)

    result = stack.backup(
        STORAGE_BACKEND="s3", S3_BUCKET=app_bucket, S3_ENDPOINT_URL="http://s3:9000", AWS_REGION="auto",
        AWS_ACCESS_KEY_ID=_KEY_ID, AWS_SECRET_ACCESS_KEY=_SECRET,
    )

    assert result.status == 0, result.output
    assert f"photos/{PHOTO}.age" in stack.objects()


def test_a_restore_never_overwrites_a_database_in_use(stack: Stack) -> None:
    stack.backup()
    stack.sql("INSERT INTO users VALUES ('bia@example.com')")

    result = stack.restore()

    assert result.status != 0
    assert "not empty" in result.output
    assert stack.sql("SELECT count(*) FROM users") == "2"


@pytest.mark.parametrize(("password", "path"), [(_DB_PASSWORD, "/{}"), ("wrong", "/{}/fail")])
def test_the_monitor_hears_how_it_went(stack: Stack, password: str, path: str) -> None:
    result = stack.backup(BACKUP_PING_URL=f"http://pings:8080/{stack.name}", PGPASSWORD=password)

    assert (result.status == 0) == (password == _DB_PASSWORD)
    assert f"GET {path.format(stack.name)} HTTP" in stack.pings.logs().decode()
