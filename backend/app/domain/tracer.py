"""Follows stolen money through the banks' records. Plain arithmetic, no model.

Inside an account the newest money leaves first, so the money of two victims stays apart.
Everyday payments belong to the owner's own money, in both directions.
"""

import asyncio
import heapq
import re
from collections import Counter
from collections.abc import Collection, Iterable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from itertools import count, takewhile

CASH = "CASH"
EVERYDAY = 1_000  # Tk. Shopping, bills and small loans between friends stay below this
DAY = timedelta(days=1)
SAME_THEFT = timedelta(minutes=10)  # whoever gets into an account empties it in one go
ABOUT = timedelta(minutes=30)  # how far off a remembered time may be
HOLDING = ("ACTIVE", "UNDER_REVIEW")  # a freeze in these states keeps the money in the account. STARTING does not yet
REAL_ID = re.compile(r"[A-Z]{2}-\d{1,12}")  # IDs can come from a caller's text and end up in a URL


def when(transfer: dict) -> datetime:
    return datetime.fromisoformat(transfer["at"])


def dealt_before(rows: list[dict], row: dict) -> bool:
    """Did the two accounts deal with each other before that night?"""
    if "dealt_before" in row:
        return row["dealt_before"]
    return any(r["other"] == row["other"] and when(r) < when(row) - DAY for r in rows)


class Lookup:
    """The City's records during one pass over a case. Each record is fetched once, so the picture is consistent."""

    def __init__(self, city, run: str):  # run: the City's run ID, R-1
        self._city, self._run = city, run
        self._asked: dict[str, asyncio.Task] = {}

    async def account(self, account_id: str) -> dict | None:
        return await self._get("accounts", account_id)

    async def transfers(self, account_id: str) -> list[dict]:
        """Oldest first, at most the newest 200. At a bank that isn't connected only tonight's, and `other` is
        filled in from GET /transfers/{ref}."""
        page = await self._get("accounts", account_id, "/transfers")
        rows = page["transfers"][::-1] if page else []
        return list(await asyncio.gather(*(self._with_other(row) for row in rows)))

    async def transfer(self, ref: str) -> dict | None:
        return await self._get("transfers", ref)

    async def _with_other(self, row: dict) -> dict:
        if "other" in row:
            return row
        if row["other_bank"] == CASH:
            return {**row, "other": CASH}
        full = await self.transfer(row["ref"])
        return {**row, "other": full["to_account" if row["dir"] == "OUT" else "from_account"] if full else None}

    async def _get(self, kind: str, record_id: str, part: str = "") -> dict | None:
        """None if the City doesn't know the ID, or the transfer hasn't happened yet."""
        if not REAL_ID.fullmatch(record_id):
            return None
        path = f"/runs/{self._run}/{kind}/{record_id}{part}"
        if path not in self._asked:
            self._asked[path] = asyncio.ensure_future(self._fetch(path))
        return await self._asked[path]

    async def _fetch(self, path: str) -> dict | None:
        try:
            return (await self._city.request("GET", path)).json()
        except Exception as error:
            if getattr(error, "status", None) == 404:
                return None
            raise


@dataclass
class Edge:
    """One transfer that carried stolen money."""

    ref: str
    at: datetime
    from_account: str
    from_bank: str
    to_account: str  # CASH if it was taken out
    to_bank: str
    amount: int
    stolen: int  # how much of it is this case's stolen money
    reason: str  # plain English, safe for every bank in the case


@dataclass
class Node:
    """An account that stolen money reached."""

    account_id: str
    bank: str
    record: dict  # GET /accounts/{account}
    transfers: list[dict]  # oldest first
    depth: int  # 1 for the first receiver
    first_at: datetime
    refs: list[str] = field(default_factory=list)  # the transfers that brought it: the TRACE evidence
    reached: int = 0
    moved_on: int = 0
    # Stolen money still in the account that `held` doesn't cover yet: never more than the unfrozen balance, if the bank shows one.
    here: int = 0


@dataclass
class Trace:
    loss: int
    cashed_out: int
    nodes: dict[str, Node]
    edges: list[Edge]
    victims: frozenset[str] = frozenset()  # the accounts the money was taken from


async def find_debits(
    look: Lookup, accounts: list[str], refs: list[str], amount: int | None, time: str | None, at: datetime
) -> list[dict]:
    """The payments out of the victim's accounts that the report is about, as GET /transfers/{ref} shows them.

    `refs`, `amount` and `time` ("23:05") are claims: the transfers in the records count. Also finds debits the victim
    did not mention. Empty if nothing fits.
    """
    claimed = await asyncio.gather(*(look.transfer(ref) for ref in dict.fromkeys(refs)))
    found = {t["ref"]: t for t in claimed if t and t["from_account"] in accounts}

    tonight, strangers = [], []  # all payments of the last day, and the larger ones to receivers never dealt with before
    for rows in await asyncio.gather(*(look.transfers(account) for account in accounts)):
        for row in rows:
            if row["dir"] == "OUT" and at - DAY <= when(row) <= at:
                tonight.append(row)
                if row["amount"] >= EVERYDAY and row["other"] not in (CASH, *accounts) and not dealt_before(rows, row):
                    strangers.append(row)
    strangers.sort(key=when)
    if not found and (amount or time):
        found = {row["ref"]: row for row in _fitting(tonight, strangers, amount, _clock(time, at), at)}
    if not found:
        return []

    def distance(row: dict) -> timedelta:
        return min(abs(when(row) - when(debit)) for debit in found.values())

    # Victims often notice one payment of several.
    while near := [row for row in strangers if row["ref"] not in found and distance(row) <= SAME_THEFT]:
        found |= {row["ref"]: row for row in near}
    total = sum(debit["amount"] for debit in found.values())
    for row in sorted((row for row in strangers if row["ref"] not in found), key=distance):
        if total + row["amount"] <= (amount or 0):
            found[row["ref"]] = row
            total += row["amount"]
    return sorted(filter(None, await asyncio.gather(*(look.transfer(ref) for ref in found))), key=when)


def _clock(time: str | None, at: datetime) -> datetime | None:
    """"23:05" as the last moment before `at` when clocks showed it."""
    try:
        hour, minute = map(int, (time or "").split(":")[:2])
        said = at.replace(hour=hour, minute=minute, second=0, microsecond=0)
    except ValueError:
        return None
    return said if said <= at else said - DAY


def _fitting(tonight: list[dict], strangers: list[dict], amount: int | None, said: datetime | None, at: datetime) -> list[dict]:
    """The payments that fit a claim without a usable transfer ID."""

    def off(row: dict) -> timedelta:  # without a claimed time the latest payment is the likeliest
        return abs(when(row) - (said or at))

    if exact := [row for row in tonight if row["amount"] == amount]:
        return [min(exact, key=lambda row: (row not in strangers, off(row)))]
    groups: list[list[dict]] = []
    for row in strangers:
        if groups and when(row) - when(groups[-1][-1]) <= SAME_THEFT:
            groups[-1].append(row)
        else:
            groups.append([row])
    fits = []
    for group in [*groups, strangers] if strangers else []:
        total, near = sum(row["amount"] for row in group), min(map(off, group))
        # People round, or remember badly. Less than half or more than double is another story, unless the time fits.
        if (amount and amount / 2 <= total <= amount * 2) or (said and near <= ABOUT):
            fits.append((abs(total - amount) if amount else 0, near, len(group), group))
    return min(fits, key=lambda fit: fit[:3])[3] if fits else []


class _Money:
    """What an account holds during the replay: the owner's own money, and what came in after the theft reached it.

    A payment keeps its parts in the order they left. So each taka has one path, and the traces of two victims
    never claim the same part of a payment, even if a mule sends their money on together.
    """

    def __init__(self, own: int, held: list[tuple[int, datetime]]):
        self.own, self.held = own, held
        self.stack: list[tuple[int, bool, datetime]] = []  # (amount, stolen?, when it came). The last one leaves first

    def add(self, parts: list[tuple[int, bool]], at: datetime) -> None:
        amount = sum(size for size, _ in parts)
        if amount < EVERYDAY and not any(stolen for _, stolen in parts):
            self.own += amount
        else:
            self.stack += [(size, stolen, at) for size, stolen in reversed(parts)]

    def pay(self, amount: int, at: datetime) -> tuple[list[tuple[int, bool]], datetime | None]:
        """The parts of this payment in the order they leave, and since when its stolen money was here."""
        small = min(amount, self.own) if amount < EVERYDAY else 0
        self.own -= small
        parts, since, stays, amount = [(small, False)], None, [], amount - small
        free = sum(size for size, stolen, _ in self.stack if stolen) - sum(frozen for frozen, start in self.held if start <= at)
        while amount and self.stack:
            size, stolen, came = self.stack.pop()
            leaves = min(size, amount, max(0, free)) if stolen else min(size, amount)
            parts.append((leaves, stolen))
            amount -= leaves
            if stolen and leaves:
                free -= leaves
                since = since or came
            if size > leaves:
                stays.append((size - leaves, stolen, came))
        self.stack += reversed(stays)
        self.own = max(0, self.own - amount)
        return [part for part in [*parts, (amount, False)] if part[0]], since


async def trace(
    look: Lookup, debits: list[dict], *, honest: Collection[str] = (), held: Iterable[tuple[str, int, datetime]] = ()
) -> Trace:
    """Replays all payments after the theft in time order. Each transfer counts once, so loops are harmless.

    honest: accounts whose own payments are not followed, because a shop may spend what it earned.
    held: what this case has frozen and still holds, as (account, amount, since). That money can't have left.
    """
    # Times have whole minutes, so the order within one is only known from the list of each account. If a replay
    # opens an account whose list disagrees, it starts again with those payments later in their minute. That is rare.
    held, late = list(held), Counter()
    for _ in range(10):
        result, early = await _replay(look, debits, honest, held, late)
        if not early:
            break
        late.update(early)
    return result


async def _replay(look: Lookup, debits: list[dict], honest: Collection[str], held: list[tuple], late: Counter) -> tuple[Trace, set[str]]:
    """The trace, and the payments it took too early in their minute."""
    result = Trace(sum(d["amount"] for d in debits), 0, {}, [], frozenset(d["from_account"] for d in debits))
    nodes, debit_refs, early = result.nodes, {d["ref"] for d in debits}, set()
    money: dict[str, _Money] = {}
    queue: list[tuple[datetime, int, int, dict]] = []
    turn, waiting, done = count(), set(), set()

    def expect(transfer: dict) -> None:
        waiting.add(transfer["ref"])
        heapq.heappush(queue, (when(transfer), late[transfer["ref"]], next(turn), transfer))

    def too_early(transfer: dict, rows: list[dict]) -> bool:
        """Does the bank list another payment of that minute before this one, and is that still waiting?"""
        before = takewhile(lambda row: row["ref"] != transfer["ref"], rows)
        return any(row["ref"] in waiting and row["ref"] not in done and row["at"] == transfer["at"] for row in before)

    async def reach(transfer: dict, depth: int) -> None:
        """Opens an account that stolen money reaches for the first time, and expects its later payments."""
        account, bank = transfer["to_account"], transfer["to_bank"]
        record, rows = await asyncio.gather(look.account(account), look.transfers(account))
        place = next((i for i, row in enumerate(rows) if row["ref"] == transfer["ref"]), None)
        later = rows[place + 1:] if place is not None else [row for row in rows if when(row) > when(transfer)]
        early.update(row["ref"] for row in later if row["ref"] in done)
        if too_early(transfer, rows):
            early.add(transfer["ref"])
        now = record.get("balance")
        if now is None:  # a bank that isn't connected: at least what it took in and did not pay out
            now = sum(month["in"] - month["out"] for month in record["monthly"])
        own = now - transfer["amount"] - sum(row["amount"] if row["dir"] == "IN" else -row["amount"] for row in later)
        nodes[account] = Node(account, bank, record, rows, depth, when(transfer))
        money[account] = _Money(max(0, own), [(amount, since) for a, amount, since in held if a == account])
        for row in later:
            mine, other = (account, bank), (row["other"], row["other_bank"])
            source, target = (mine, other) if row["dir"] == "OUT" else (other, mine)
            expect({"ref": row["ref"], "at": row["at"], "amount": row["amount"], "from_account": source[0], "from_bank": source[1],
                    "to_account": target[0], "to_bank": target[1]})

    await asyncio.gather(*(get(d["to_account"]) for d in debits if d["to_account"] != CASH for get in (look.account, look.transfers)))
    for debit in sorted(debits, key=when):
        expect(debit)
    while queue:
        at, _, _, t = heapq.heappop(queue)
        if t["ref"] in done:
            continue
        source, target, amount = t["from_account"], t["to_account"], t["amount"]
        # The limit only matters if two lists contradict each other.
        if late[t["ref"]] < 50 and any(too_early(t, nodes[account].transfers) for account in (source, target) if account in nodes):
            late[t["ref"]] += 1
            expect(t)
            continue
        done.add(t["ref"])
        first = t["ref"] in debit_refs
        parts, since = [(amount, first)], None
        if not first and source in money and source not in honest and source not in result.victims and nodes[source].reached >= EVERYDAY:
            parts, since = money[source].pay(amount, at)
        stolen = sum(size for size, bad in parts if bad)
        if stolen:
            result.edges.append(Edge(t["ref"], at, source, t["from_bank"], target, t["to_bank"], amount, stolen,
                                     _reason(target, amount, stolen, since and at - since)))
            if not first:  # a debit is never returned money that moves on, even if the thief had paid something back
                nodes[source].moved_on += stolen
            if target == CASH:
                result.cashed_out += stolen
            elif target not in nodes:
                await reach(t, 1 if first else nodes[source].depth + 1)
        if target in money:
            money[target].add(parts, at)
            if stolen:
                nodes[target].reached += stolen
                nodes[target].refs.append(t["ref"])

    for node in nodes.values():
        node.here = node.reached - node.moved_on - sum(amount for account, amount, _ in held if account == node.account_id)
        if node.record.get("balance") is not None:
            frozen = sum(f["amount"] for f in node.record["freezes"] if f["status"] in HOLDING)
            node.here = min(node.here, node.record["balance"] - frozen)
        node.here = max(0, node.here)
    return result, early


def _reason(target: str, amount: int, stolen: int, stayed: timedelta | None) -> str:
    if stayed is None:
        return "Paid out of the customer's account in this theft."
    minutes = round(stayed.total_seconds() / 60)
    text = f"{'Taken out in cash' if target == CASH else 'Left'} {minutes} minute{'' if minutes == 1 else 's'} after the stolen money came in."
    return text + (" The newest money counts as leaving first." if stolen == amount else " Only part of this payment was stolen money.")
