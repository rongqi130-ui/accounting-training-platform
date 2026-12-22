"""Copy a migrated SQLite snapshot into a NEW MySQL database and compare every field.

Use the native mysql command line client. A failed import never activates a database.
"""
import json
import re
import subprocess
from datetime import datetime
from decimal import Decimal
from itertools import zip_longest


def literal(value):
    if value is None:
        return 'NULL'
    if isinstance(value, bytes):
        return "X'" + value.hex() + "'"
    if isinstance(value, str):
        return "_utf8mb4 X'" + value.encode().hex() + "'"
    return str(value)


def comparable(value, kind):
    if value is None:
        return None
    if kind == 'blob':
        return value
    if isinstance(value, bytes):
        value = value.decode()
    if kind == 'json':
        return json.loads(value)
    if kind == 'number':
        return Decimal(str(value))
    if kind == 'datetime':
        return datetime.fromisoformat(value)
    return value


def tables(source):
    for (table,) in source.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"):
        if table.startswith('sqlite_'):
            continue
        if not re.fullmatch(r'\w+', table):
            raise ValueError(table)
        fields = source.execute(f'PRAGMA table_info(`{table}`)').fetchall()
        pk = next(f[1] for f in fields if f[5])
        yield table, [f[1] for f in fields], pk


def import_new(cli, source, name, ddl):
    if not re.fullmatch(r'[a-z][a-z0-9_]{0,62}', name):
        raise ValueError(name)
    if source.execute('PRAGMA foreign_key_check').fetchone():
        raise ValueError('SQLite foreign keys invalid')
    # CREATE DATABASE deliberately fails for any pre-existing target.
    setup = f"CREATE DATABASE `{name}` CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_bin; USE `{name}`;\n"
    statements = [s for s in ddl.splitlines() if s.strip()]
    if any(not s.endswith(';') for s in statements):
        raise ValueError('Expected one DDL statement per line')
    # Apply foreign keys last, with checks enabled so MySQL checks existing rows.
    before = [s for s in statements if ' FOREIGN KEY ' not in s]
    after = [s for s in statements if ' FOREIGN KEY ' in s]
    subprocess.run(cli, input=(setup + '\n'.join(before)).encode(), check=True)
    with subprocess.Popen([*cli, name], stdin=subprocess.PIPE) as proc:
        def send(s):
            proc.stdin.write((s + ';\n').encode())
        send("SET SESSION sql_mode='STRICT_ALL_TABLES,NO_AUTO_VALUE_ON_ZERO'")
        send("START TRANSACTION")
        for table, columns, pk in tables(source):
            names = ','.join(f'`{col}`' for col in columns)
            rows = source.execute(f'SELECT {names} FROM `{table}` ORDER BY `{pk}`')
            prefix = f'INSERT INTO `{table}` ({names}) VALUES '
            values, size = [], 0
            for row in rows:
                chunk = '(' + ','.join(map(literal, row)) + ')'
                if values and (size + len(chunk) > 4000000 or len(values) >= 500):
                    send(prefix + ','.join(values))
                    values, size = [], 0
                values.append(chunk)
                size += len(chunk)
            if values:
                send(prefix + ','.join(values))
        send('COMMIT')
        known = {item[0] for item in tables(source)}
        for table, seq in source.execute('SELECT name,seq FROM sqlite_sequence'):
            if table in known:
                send(f'ALTER TABLE `{table}` AUTO_INCREMENT={int(seq)+1}')
        proc.stdin.write(('\n'.join(after)+'\n').encode())
        proc.stdin.close()
        if proc.wait():
            raise RuntimeError(f'Import failed: {name}')


def verify(cli, source, name):
    results = {}
    cmd = [*cli, '--quick', name]
    for table, columns, pk in tables(source):
        types = subprocess.check_output([*cmd, '-e', f'SHOW COLUMNS FROM `{table}`']).decode().splitlines()
        types = {s.split('\t')[0]: s.split('\t')[1] for s in types if s}
        if set(types) != set(columns):
            raise ValueError(f'{table}: column mismatch')
        kinds = []
        for col in columns:
            typ = types[col]
            kinds.append('number' if re.match(r'(tinyint|smallint|int|bigint|decimal|double|float)', typ)
                         else 'blob' if 'blob' in typ else typ.split('(')[0])
        names = ','.join(f'`{col}`' for col in columns)
        expr = ','.join(f'HEX(CAST(`{col}` AS BINARY))' for col in columns)
        expected = source.execute(f'SELECT {names} FROM `{table}` ORDER BY `{pk}`')
        sql = f'SELECT {expr} FROM `{table}` ORDER BY `{pk}`'
        count = 0
        with subprocess.Popen([*cmd, '-e', sql], stdout=subprocess.PIPE) as proc:
            for row, line in zip_longest(expected, proc.stdout):
                if row is None or line is None:
                    raise ValueError(f'{table}: row count mismatch at {count}')
                actual = line.rstrip(b'\r\n').split(b'\t')
                if len(actual) != len(columns):
                    raise ValueError(f'{table}: field count mismatch')
                for col, kind, value, raw in zip(columns, kinds, row, actual):
                    decoded = None if raw == b'NULL' else bytes.fromhex(raw.decode())
                    if comparable(value, kind) != comparable(decoded, kind):
                        raise ValueError(f'{table}.{col}: mismatch at row {count+1}')
                count += 1
            if proc.wait():
                raise RuntimeError(table)
        results[table] = count
        if count > 1000:
            print(name, table, count, flush=True)
    return results
