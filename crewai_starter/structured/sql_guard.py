"""Restrictive DuckDB SELECT subset, canonicalized through SQLGlot before execution."""
import re
import logging
import sqlglot
from sqlglot import exp
from sqlglot.errors import ErrorLevel

# Parser warnings on unsupported commands may echo raw SQL. Suppress them.
logging.getLogger("sqlglot").setLevel(logging.ERROR)

# Exact allowlist, not a keyword blacklist. No arbitrary functions or subqueries.
_ALLOWED = set("""
Select From Table TableAlias Identifier Column Star Alias Literal Null Boolean
Distinct Where Group Having Order Ordered Limit Join Paren And Or Not EQ NEQ GT GTE LT LTE
Is Between In Like ILike Add Sub Mul Div Mod Neg Count Sum Avg Min Max Round
Abs Coalesce Nullif Case If Cast TryCast DataType DataTypeParam TimestampTrunc DateTrunc Extract Var
Lower Upper Trim Length
""".split())
_ROOT_ARGS = {"expressions","from_","joins","where","group","having","order","limit","distinct"}
_ID = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,62}$")
_DATE_PARTS={"YEAR","QUARTER","MONTH","WEEK","DAY","HOUR","MINUTE","SECOND"}
_CAST_TYPES={"BIGINT","INT","INTEGER","DOUBLE","FLOAT","VARCHAR","TEXT","BOOLEAN","DATE","TIMESTAMP","DECIMAL"}


class InvalidSQL(ValueError):
    pass


def reject():
    raise InvalidSQL("Only a single approved analytical SELECT query is allowed.")


def _present(node,allowed):
    return all(k in allowed or v is None or v is False or v==[] for k,v in node.args.items())


def _join_pairs(expr):
    if isinstance(expr,exp.And):
        return _join_pairs(expr.left)+_join_pairs(expr.right)
    if isinstance(expr,exp.Paren):
        return _join_pairs(expr.this)
    if not isinstance(expr,exp.EQ) or not isinstance(expr.left,exp.Column) or not isinstance(expr.right,exp.Column):
        reject()
    return [(expr.left,expr.right)]


def validate_sql(sql, schemas, max_rows):
    """Return canonical executable SQL and actually referenced table names."""
    if not isinstance(sql,str) or not 1<=len(sql)<=4000 or not 1<=max_rows<=200:
        reject()
    try:
        statements=sqlglot.parse(sql,read="duckdb",error_level=ErrorLevel.RAISE)
        if len(statements)!=1 or type(statements[0]) is not exp.Select:
            reject()
        tree=statements[0]
        nodes=list(tree.walk())
        if len(nodes)>250 or not _present(tree,_ROOT_ARGS):
            reject()
        for node in nodes:
            if type(node).__name__ not in _ALLOWED: reject()
            if isinstance(node,exp.Identifier) and not _ID.fullmatch(node.name): reject()
            if isinstance(node,exp.Literal) and (len(str(node.this))>500): reject()
            if isinstance(node,exp.Var) and str(node.this).upper() not in _DATE_PARTS: reject()
            if isinstance(node,exp.DataType):
                if node.this.value not in _CAST_TYPES or node.args.get("nested") or len(node.expressions)>2: reject()
                for param in node.expressions:
                    if not isinstance(param,exp.DataTypeParam) or not isinstance(param.this,exp.Literal) or not param.this.is_int or not 0<=int(param.this.this)<=38: reject()
            if isinstance(node,exp.Star) and not _present(node,set()): reject()
            if isinstance(node,exp.Column) and not _present(node,{"this","table"}): reject()
            if isinstance(node,exp.Table) and (not isinstance(node.this,exp.Identifier) or not _present(node,{"this","alias"})): reject()
            if isinstance(node,exp.TableAlias) and not _present(node,{"this"}): reject()
        from_=tree.args.get("from_")
        if from_ is None or not isinstance(from_.this,exp.Table): reject()
        joins=tree.args.get("joins") or []
        if len(joins)>2: reject()
        tables={k.casefold():{c.casefold() for c in v} for k,v in schemas.items()}
        aliases={}
        referenced=[]
        def add_table(node):
            if not isinstance(node,exp.Table): reject()
            name=node.name.casefold()
            alias=node.alias_or_name.casefold()
            if name not in tables or alias in aliases: reject()
            aliases[alias]=tables[name]
            if name not in referenced: referenced.append(name)
            return alias
        add_table(from_.this)
        for join in joins:
            if not _present(join,{"this","on","side","kind"}) or join.side not in {"","LEFT"} or join.kind not in {"","INNER","OUTER"} or (join.kind=="OUTER" and join.side!="LEFT"):
                reject()
            previous=set(aliases)
            alias=add_table(join.this)
            if join.args.get("on") is None: reject()
            for a,b in _join_pairs(join.args["on"]):
                sides={a.table.casefold(),b.table.casefold()}
                if alias not in sides or not sides.intersection(previous) or len(sides)!=2: reject()
        output_aliases={a.alias.casefold() for a in tree.expressions if isinstance(a,exp.Alias)}
        for column in tree.find_all(exp.Column):
            name=column.name.casefold()
            qualifier=column.table.casefold()
            if qualifier:
                if qualifier not in aliases or (name!="*" and name not in aliases[qualifier]): reject()
            elif name!="*" and not any(name in cs for cs in aliases.values()):
                # Output aliases are valid only in grouping/having/ordering,
                # not a way to smuggle a hidden column into the projection.
                if name not in output_aliases or column.find_ancestor(exp.Group,exp.Having,exp.Order) is None:
                    reject()
        limit=tree.args.get("limit")
        cap=max_rows+1
        if limit is not None:
            if not _present(limit,{"expression"}) or not isinstance(limit.expression,exp.Literal) or not limit.expression.is_int:
                reject()
            number=int(limit.expression.this)
            if number<0: reject()
            cap=min(cap,number)
        tree.set("limit",exp.Limit(expression=exp.Literal.number(cap)))
        # Strip all parsed comments. Never execute original untrusted SQL.
        for node in tree.walk():
            node.comments=[]
        return tree.sql(dialect="duckdb",unsupported_level=ErrorLevel.RAISE),referenced
    except InvalidSQL:
        raise
    except Exception:
        raise InvalidSQL("SQL could not be validated against the analytical SELECT policy.") from None
