# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

import argparse
import getpass
import time

from sqlalchemy import inspect, select

from app.core.config import get_settings
from app.core.db import all_models, session_factory
from app.modules.hospital_integration.adapters import DemoHospitalAdapter
from app.modules.hospital_integration.service import sync_encounters
from app.modules.identity.models import User
from app.modules.identity.service import hash_password
from app.modules.transcription.service import due_jobs
from app.modules.transcription.worker import run_job


def seed_demo():
    if get_settings().app_env == "production":
        raise SystemExit("生产环境禁止导入演示数据")
    with session_factory().begin() as db:
        if inspect(db.get_bind()).has_table("dataset_cases"):
            print("当前使用数据集模拟库，跳过默认演示数据导入。")
            return
        for username, name, department, role in [
            ("doctor", "测试医生", "神经外科", "doctor"),
            ("other", "其他科室测试医生", "外科", "doctor"),
            ("admin", "测试管理员", "测试", "admin"),
        ]:
            existing = db.scalar(select(User).where(User.username == username))
            if existing is None:
                db.add(User(username=username, name=name, department=department, role=role,
                            password_hash=hash_password("demo-change-me")))
            elif existing.name == name and existing.role == role and username == "doctor":
                # Migrate only the known demo account; preserve its password and permissions.
                existing.department = department
        db.flush()
        sync_encounters(db, DemoHospitalAdapter())
    print("演示数据已导入；doctor / other / admin，密码 demo-change-me。仅用于本地测试。")


def main():
    all_models()
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("seed-demo")
    review_cases = sub.add_parser("seed-review-cases")
    review_cases.add_argument("--reset", action="store_true")
    review_suite = sub.add_parser("seed-review-suite")
    review_suite.add_argument("--reset", action="store_true")
    processed_cases = sub.add_parser("seed-processed-cases")
    processed_cases.add_argument("--reset", action="store_true")
    worker = sub.add_parser("worker")
    worker.add_argument("--once", action="store_true")
    worker.add_argument("--poll", type=float, default=2)
    create_user = sub.add_parser("create-user")
    create_user.add_argument("username")
    create_user.add_argument("--name", required=True)
    create_user.add_argument("--department", required=True)
    create_user.add_argument("--role", choices=["doctor", "admin"], default="doctor")
    purge = sub.add_parser("purge-audio")
    purge.add_argument("--older-than-days", type=int, required=True)
    purge.add_argument("--apply", action="store_true")
    purge.add_argument("--limit", type=int, default=100)
    arguments = parser.parse_args()
    if arguments.command == "seed-demo":
        seed_demo()
    elif arguments.command == "purge-audio":
        if arguments.older_than_days < 1 or not 1 <= arguments.limit <= 1000:
            raise SystemExit("保留天数至少 1 天，单次上限为 1 到 1000")
        import json

        from app.modules.audio.retention import purge_expired_audio
        print(json.dumps(purge_expired_audio(arguments.older_than_days, arguments.apply, arguments.limit), ensure_ascii=False))
        if not arguments.apply:
            print("仅预览；没有清理任何文件。执行清理需要 --apply。")
    elif arguments.command == "create-user":
        password = getpass.getpass("Password (12+ characters): ")
        if len(password) < 12:
            raise SystemExit("密码至少 12 位")
        with session_factory().begin() as db:
            db.add(User(username=arguments.username, name=arguments.name, department=arguments.department,
                        role=arguments.role, password_hash=hash_password(password)))
        print("用户已创建；患者授权由医院同步适配器导入。")
    elif arguments.command == "seed-review-cases":
        from app.dev_review_cases import seed_review_cases
        seed_review_cases(reset=arguments.reset)
    elif arguments.command == "seed-review-suite":
        from app.dev_review_suite import seed_review_suite
        seed_review_suite(reset=arguments.reset)
    elif arguments.command == "seed-processed-cases":
        from app.dev_processed_cases import seed_processed_cases
        seed_processed_cases(reset=arguments.reset)
    else:
        if get_settings().task_mode != "local":
            raise SystemExit("Celery 模式请启动专用 Celery Worker")
        try:
            while True:
                with session_factory()() as db:
                    ids = due_jobs(db, limit=10)
                for job_id in ids:
                    run_job(job_id)
                from app.modules.reasonableness.scheduler import tick as review_tick
                review_tick()
                if arguments.once:
                    break
                time.sleep(max(0.1, arguments.poll))
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
