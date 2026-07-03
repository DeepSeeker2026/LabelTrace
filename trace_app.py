import streamlit as st
import pandas as pd
import pyodbc
import re

###------------------------------------------------------------------------------------------------------------------------

# 这是一个基于 Streamlit 的应用，用于解析报检二维码并提取信息。
# 我们使用 SQL Server 数据库存储报检信息。
# 数据库连接信息在侧边栏配置中中配置。

# 安装的步骤说明：
# 1. 安装 Streamlit 应用。
# 2. 安装 pyodbc 库。
# 3. 安装 pandas 库。

# 执行命令：
# A.安装库： pip install streamlit pyodbc pandas
# B.运行应用： streamlit run trace_app.py

# 工序追溯的操作步骤说明：
# 1. 配置数据库连接信息。
# 2. 输入报检二维码，按照提示命令解析出：发货单号，品名，DC号，重量
# 3. 点击追溯物料详情按钮，应用将根据解析出的发货单号，品名，DC号，重量查询数据库，并将显示发货单中该物料标签的详细信息。
# 4. 同时应用也显示追溯到各工艺的详细信息，如碰到并包，应用会显示并包的各个分支，分支追溯展开会进一步追溯到每个分支的首道工序或者再次碰到并包工序。

# this is a trace label application for trace material label
# Operation procedures:
# 1. Con# figure database connection information.
# 2. Enter the inspection QR code to parse: Delivery No, Product Name, and Weight.
# 3. Click the "Trace Material Details" button. The application will query the database based on the parsed Delivery No, Product Name, and Weight, and display the detailed material label information from the delivery order.
# 4. The application also displays detailed traceability information for each process. If bundling is encountered, it shows each branch. Expanding a branch will further trace back to the first process or until another bundling process is found.

###------------------------------------------------------------------------------------------------------------------------

"""
工序追溯的操作步骤：
1. 配置数据库连接参数（跳过）。
2. 输入报检二维码，点击“解析二维码”按钮，解析码中的信息：发货单号，品名，DC号，重量。
3. 点击“追溯物料详情”按钮，系统根据解析出的发货单号，品名，DC号，重量查询数据库，并显示发货单中该物料标签的详细信息。
4. 同时应用也显示追溯到各工艺的详细信息，如碰到并包应用会显示并包的各个分支，展开分支会进一步追溯到每个分支的首道工序或者再次碰到并包工序。
"""


# ==========================================
# 1. 数据库连接管理 (Database Connection)
# ==========================================

def get_db_connection():
    """
    根据侧边栏配置获取数据库连接
    """
    if st.session_state.get('is_demo', True):
        return None
    
    conn_str = (
        f"DRIVER={{SQL Server}};"
        f"SERVER={st.session_state.db_server};"
        f"DATABASE={st.session_state.db_name};"
        f"UID={st.session_state.db_user};"
        f"PWD={st.session_state.db_password}"
    )
    try:
        conn = pyodbc.connect(conn_str, timeout=5)
        return conn
    except Exception as e:
        st.error(f"数据库连接失败: {e}")
        return None

def run_query(sql, params=None, show_error=True):
    """
    执行 SQL 查询并返回 DataFrame，自动处理重复列名
    """
    conn = get_db_connection()
    if not conn:
        return pd.DataFrame()
    
    try:
        cursor = conn.cursor()
        cursor.execute(sql, params or ())
        if cursor.description is None:
            conn.close()
            return pd.DataFrame()
        columns = [item[0] for item in cursor.description]
        rows = cursor.fetchall()
        df = pd.DataFrame.from_records(rows, columns=columns)
        conn.close()
        
        # 处理重复列名 (Streamlit/PyArrow 不支持重复列名)
        if not df.empty:
            cols = pd.Series(df.columns)
            for item in cols[cols.duplicated()].unique():
                mask = cols == item
                indices = cols.index[mask]
                for i, idx in enumerate(indices):
                    if i > 0:
                        cols[idx] = f"{item}_{i}"
            df.columns = cols
            
        return df
    except Exception as e:
        if show_error:
            st.warning(f"查询执行失败: {e}")
        if conn: conn.close()
        return pd.DataFrame()

# ==========================================
# 2. 解析逻辑 (Parsing Logic)
# ==========================================

def parse_qr_code(qr_text):
    """
    根据规则解析报检二维码
    LR|HX|FSAPH21K987-G|||A-2|D260318007|2003N703262B|LG2026030060|9.560|1368.157|20260320
    解析的时候去掉每个字段的收尾空格
    """
    if not qr_text:
        return None
    
    # 去掉首尾空格并按 | 分割
    parts = [p.strip() for p in qr_text.split('|')]
    
    # 如果分割后的部分不足，可能是格式不对
    if len(parts) < 10:
        return {
            "error": f"二维码格式不完整，解析到 {len(parts)} 个字段，预期至少 10 个。",
            "raw_parts": parts
        }
    
    try:
        data = {
            "product_name": parts[3],      # 第3个字段 (Index 2): 品名
            "delivery_no": parts[7],       # 第7个字段 (Index 6): 发货单号
            "dc_no": parts[8],             # 第8个字段 (Index 7): DC号
            "weight": parts[10],            # 第10个字段 (Index 9): 重量
            "raw_parts": parts             # 保留原始字段供调试
        }
        return data
    except Exception as e:
        return {
            "error": f"解析异常: 请检查二维码格式。{str(e)}",
            "raw_parts": parts
        }

# ==========================================
# 3. 数据库查询逻辑 (DB Queries)
# ==========================================

def get_delivery_label_info(product_name, delivery_no, dc_no, weight, is_demo=True):
    """
    根据第1步解析的字段查询标签号信息，优先使用DC号，DC号为空时使用重量
    """
    if is_demo:
        # Mock 数据
        df = pd.DataFrame([{
            "发货单号": delivery_no or "D260318007",
            "品名": product_name or "FSAPH21K987-G",
            "DC号": dc_no or "2003N703262B",
            "发货时间": "2026-03-18 10:14:31",
            "标签号": "2603170835238",
            "版本": "A-2",
            "重量": 9.560,
            "数量": 1368157.0  # 模拟原始数值，如 1368157
        }])
    else:
        # 优先使用DC号查询
        if dc_no and dc_no.strip():
            sql = """
            SELECT dd.*, d.*,
                   d.DeliveryNo as 发货单号, dd.ProductName as 品名, dd.DC as DC号, d.CreateDate as 发货时间, 
                   dd.LabelQRCode as 标签号, dd.Version as 版本, dd.Weight as 重量, dd.Quantity as 数量  
            FROM DeliveryDetail dd 
            join Delivery d on d.DeliveryID = dd.DeliveryID 
            WHERE dd.ProductName = ? and d.DeliveryNo = ? and dd.DC = ?
            """
            try:
                df = run_query(sql, (product_name, delivery_no, dc_no))
                # 如果DC号查询无结果，回退到重量查询
                if df.empty:
                    st.info(f"DC号查询无结果，尝试使用重量匹配...")
                else:
                    return df
            except Exception as e:
                st.warning(f"DC号查询失败，尝试使用重量匹配...")
        
        # DC号为空或查询失败，使用重量查询
        sql = """
        SELECT dd.*, d.*,
               d.DeliveryNo as 发货单号, dd.ProductName as 品名, dd.DC as DC号, d.CreateDate as 发货时间, 
               dd.LabelQRCode as 标签号, dd.Version as 版本, dd.Weight as 重量, dd.Quantity as 数量  
        FROM DeliveryDetail dd 
        join Delivery d on d.DeliveryID = dd.DeliveryID 
        WHERE dd.ProductName = ? and d.DeliveryNo = ? and CAST(dd.Weight AS FLOAT) = CAST(? AS FLOAT)
        """
        try:
            weight_val = float(weight) if weight else 0.0
            df = run_query(sql, (product_name, delivery_no, weight_val))
        except ValueError:
            st.error(f"重量格式错误: {weight}")
            return pd.DataFrame()
        except Exception as e:
            st.error(f"查询错误: {e}")
            return pd.DataFrame()

    # 处理单位转换：数量除以1000并保留3位有效数字，重命名列
    if not df.empty:
        if "数量" in df.columns:
            df["数量(K)"] = (pd.to_numeric(df["数量"], errors="coerce") / 1000).round(3)
        if "重量" in df.columns:
            df["重量(Kg)"] = pd.to_numeric(df["重量"], errors="coerce").round(2)
    return df

def get_external_label_info(label_code, is_demo=True):
    """
    获取外部标签追溯数据
    """
    if is_demo:
        return pd.DataFrame([{
            "品名": "External-Prod-01",
            "Hub信息": "HUB-A",
            "版本": "V1",
            "DC号": "DC-2026",
            "重量": 5.0,
            "数量": 100,
            "机台号": "M01",
            "原始码": "EXT-QR-001",
            "标签号": label_code,
            "收料人": "管理员"
        }])

    sql = """
    SELECT 
        extL.NewProductName as 品名, 
        extL.ProductRemark as Hub信息, 
        extL.Version as 版本, 
        extL.PreShipmentDC as DC号, 
        extL.Weight as 重量, 
        extL.Quantity as 数量, 
        extL.LabelID as 机台号, 
        extL.QRCode as 原始码, 
        extL.LGQRCode as 标签号, 
        u.UserName as 收料人 
    FROM ExternalMaterialLabelMap extL 
    join Users u on extL.CreateUserID = u.UserID 
    WHERE extL.LGQRCode = ?
    order by extL.CreateDate DESC
    """
    return run_query(sql, (label_code,))


@st.cache_data(ttl=60, show_spinner=False)
def get_work_detail_info(label_code, is_demo=True):
    """
    查询内部料工序明细信息
    """
    if is_demo:
        # Mock 追溯链条数据 (保持原有演示逻辑)
        mock_data = {
            "2603170835238": {
                "cOldLabelCode": "2603160012345", 
                "cLabelCode": "2603170835238", 
                "cType": "MCE", 
                "cRoutingName": "包装", 
                "cProductName": "FSAPH21K987-G", 
                "iWeight": 9.560, 
                "dDate": "2026-03-17 14:00"
            },
            "2603160012345": {
                "cOldLabelCode": "2603150099991,2603150099992,", # 模拟并包
                "cLabelCode": "2603160012345", 
                "cType": "ADD", 
                "cRoutingName": "检验", 
                "cProductName": "FSAPH21K987-G", 
                "iWeight": 10.2, 
                "dDate": "2026-03-16 10:00"
            },
            "2603150099991": {
                "cOldLabelCode": "", 
                "cLabelCode": "2603150099991", 
                "cType": "HDD", 
                "cRoutingName": "成型", 
                "cProductName": "FSAPH21K987-G", 
                "iWeight": 5.1, 
                "dDate": "2026-03-15 08:00"
            },
            "2603150099992": {
                "cOldLabelCode": "", 
                "cLabelCode": "2603150099992", 
                "cType": "HDD", 
                "cRoutingName": "成型", 
                "cProductName": "FSAPH21K987-G", 
                "iWeight": 5.1, 
                "dDate": "2026-03-15 08:10"
            }
        }
        if label_code in mock_data:
            return pd.DataFrame([mock_data[label_code]])
        return pd.DataFrame()

    # 先尝试完整查询（与C#原始代码完全一致）
    sql = """
    SELECT cOldLabelCode, cLabelCode, cType, a.cRoutingName, d.cRoutingCode, 
           c.cProductName, c.cVersion, a.iWeight, a.iProductRate, a.iQuantity, 
           a.cMchNo, a.cChecker, a.cTechnician, a.cWeigher, a.dDate, cDept, 
           a.cRevisor, a.cGRN 
    FROM (SELECT * from WorkDetail wd WHERE cLabelCode = ? and (iDeleted is null or iDeleted != 1) ) as a
    inner join WorkInfo b on a.cWorkId = b.cWorkId
    inner join ProductInfo c on b.cProductId = c.cProductId
    inner join BaseRouting d on d.cRoutingName = a.cRoutingName 
    order by cRoutingCode asc
    """
    df = run_query(sql, (label_code,), show_error=False)
    
    # 如果查询失败（异常）或返回空，尝试逐步降级
    if df is not None and not df.empty:
        return df
    
    # 记录错误信息
    error_msg = ""
    
    # 降级1: 只 join WorkInfo 和 ProductInfo（使用 left join）
    sql_no_basrouting = """
    SELECT cOldLabelCode, cLabelCode, c.cType, a.cRoutingName, 
           c.cProductName, c.cVersion, a.iWeight, a.iProductRate, a.iQuantity, 
           a.cMchNo, a.cChecker, a.cTechnician, a.cWeigher, a.dDate, cDept, 
           a.cRevisor, a.cGRN 
    FROM (SELECT * from WorkDetail wd WHERE cLabelCode = ? and (iDeleted is null or iDeleted != 1) ) as a
    left join WorkInfo b on a.cWorkId = b.cWorkId
    left join ProductInfo c on b.cProductId = c.cProductId
    """
    df2 = run_query(sql_no_basrouting, (label_code,), show_error=False)
    if df2 is not None and not df2.empty:
        return df2
    error_msg += "降级1失败: 去掉BaseRouting "
    
    # 降级2应该只 join WorkDetail → WorkInfo（去掉 ProductInfo）
    sql_only_product = """
    SELECT cOldLabelCode, cLabelCode, a.cRoutingName, 
           a.iWeight, a.iProductRate, a.iQuantity, 
           a.cMchNo, a.cChecker, a.cTechnician, a.cWeigher, a.dDate, cDept, 
           a.cRevisor, a.cGRN, a.cWorkId
    FROM (SELECT * FROM WorkDetail wd WHERE cLabelCode = ? AND (iDeleted IS NULL OR iDeleted != 1)) AS a
    LEFT JOIN WorkInfo b ON a.cWorkId = b.cWorkId
    """

    df3 = run_query(sql_only_product, (label_code,), show_error=False)
    if df3 is not None and not df3.empty:
        return df3
    error_msg += "| 降级2失败: 只join ProductInfo "
    
    # 降级3: 只查 WorkDetail 表所有字段
    sql_simple = """
    SELECT * FROM WorkDetail 
    WHERE cLabelCode = ? and (iDeleted is null or iDeleted != 1)
    """
    df4 = run_query(sql_simple, (label_code,), show_error=False)
    if df4 is not None and not df4.empty:
        # 如果能查到数据，尝试补救查询：从 WorkInfo + ProductInfo 补充产品名和类型
        try:
            work_id = df4.iloc[0].get('cWorkId')
            if work_id and pd.notna(work_id):
                # 查 WorkInfo 获取 cProductId
                sql_workinfo = "SELECT cProductId FROM WorkInfo WHERE cWorkId = ?"
                df_workinfo = run_query(sql_workinfo, (work_id,), show_error=False)
                
                if df_workinfo is not None and not df_workinfo.empty:
                    product_id = df_workinfo.iloc[0].get('cProductId')
                    if product_id and pd.notna(product_id):
                        # 查 ProductInfo 获取产品名和类型
                        sql_productinfo = "SELECT cProductName, cType, cVersion FROM ProductInfo WHERE cProductId = ?"
                        df_productinfo = run_query(sql_productinfo, (product_id,), show_error=False)
                        
                        if df_productinfo is not None and not df_productinfo.empty:
                            # 把产品信息合并到 WorkDetail 数据中
                            product_name = df_productinfo.iloc[0].get('cProductName', '')
                            product_type = df_productinfo.iloc[0].get('cType', '')
                            product_version = df_productinfo.iloc[0].get('cVersion', '')
                            
                            df4['cProductName'] = product_name
                            df4['cType'] = product_type
                            df4['cVersion'] = product_version
        except Exception as e:
            pass  # 补救查询失败不影响返回 WorkDetail 数据
        
        return df4
    
    # 最后尝试去掉空格查询
    if label_code.strip() != label_code:
        df5 = run_query(sql_simple, (label_code.strip(),), show_error=False)
        if df5 is not None and not df5.empty:
            return df5
    
    return pd.DataFrame()


def _parse_parent_labels(old_label_str):
    """解析前道标签号，兼容单个标签末尾逗号和多个并包标签。"""
    if old_label_str is None:
        return []
    return [item.strip() for item in str(old_label_str).split(",") if item and item.strip()]


@st.cache_data(ttl=60, show_spinner=False)
def get_trace_chain_data(start_label, is_demo=True):
    """
    使用递归 CTE 一次取回从当前标签往前的完整链路。
    """
    if is_demo:
        rows = []
        visited = set()

        def _walk(label, level):
            if not label or label in visited:
                return
            visited.add(label)
            df = get_work_detail_info(label, is_demo=True)
            if df.empty:
                return
            row = df.iloc[0].to_dict()
            row["trace_level"] = level
            rows.append(row)
            for parent in _parse_parent_labels(row.get("cOldLabelCode", "")):
                _walk(parent, level + 1)

        _walk(start_label, 0)
        return pd.DataFrame(rows)

    sql = """
    ;WITH TraceChain AS (
        SELECT
            0 AS trace_level,
            a.cOldLabelCode,
            a.cLabelCode,
            c.cType,
            a.cRoutingName,
            d.cRoutingCode,
            c.cProductName,
            c.cVersion,
            a.iWeight,
            a.iProductRate,
            a.iQuantity,
            a.cMchNo,
            a.cChecker,
            a.cTechnician,
            a.cWeigher,
            a.dDate,
            cDept,
            a.cRevisor,
            a.cGRN,
            CAST('|' + a.cLabelCode + '|' AS NVARCHAR(MAX)) AS trace_path
        FROM (SELECT * FROM WorkDetail wd WHERE cLabelCode = ? AND (iDeleted IS NULL OR iDeleted != 1)) AS a
        INNER JOIN WorkInfo b ON a.cWorkId = b.cWorkId
        INNER JOIN ProductInfo c ON b.cProductId = c.cProductId
        INNER JOIN BaseRouting d ON d.cRoutingName = a.cRoutingName

        UNION ALL

        SELECT
            parent.trace_level + 1 AS trace_level,
            child.cOldLabelCode,
            child.cLabelCode,
            c.cType,
            child.cRoutingName,
            d.cRoutingCode,
            c.cProductName,
            c.cVersion,
            child.iWeight,
            child.iProductRate,
            child.iQuantity,
            child.cMchNo,
            child.cChecker,
            child.cTechnician,
            child.cWeigher,
            child.dDate,
            child.cDept,
            child.cRevisor,
            child.cGRN,
            CAST(parent.trace_path + child.cLabelCode + '|' AS NVARCHAR(MAX)) AS trace_path
        FROM TraceChain parent
        CROSS APPLY (
            SELECT LTRIM(RTRIM(value)) AS parent_label
            FROM STRING_SPLIT(parent.cOldLabelCode, ',')
            WHERE LTRIM(RTRIM(value)) <> ''
        ) labels
        INNER JOIN WorkDetail child
            ON child.cLabelCode = labels.parent_label
           AND (child.iDeleted IS NULL OR child.iDeleted != 1)
        INNER JOIN WorkInfo b ON child.cWorkId = b.cWorkId
        INNER JOIN ProductInfo c ON b.cProductId = c.cProductId
        INNER JOIN BaseRouting d ON d.cRoutingName = child.cRoutingName
        WHERE parent.trace_path NOT LIKE '%|' + child.cLabelCode + '|%'
    )
    SELECT
        trace_level,
        cOldLabelCode,
        cLabelCode,
        cType,
        cRoutingName,
        cRoutingCode,
        cProductName,
        cVersion,
        iWeight,
        iProductRate,
        iQuantity,
        cMchNo,
        cChecker,
        cTechnician,
        cWeigher,
        dDate,
        cDept,
        cRevisor,
        cGRN
    FROM TraceChain
    ORDER BY trace_level ASC, cRoutingCode ASC
    OPTION (MAXRECURSION 100)
    """
    return run_query(sql, (start_label,), show_error=False)


def build_trace_context(start_label, is_demo):
    """构建倒序追溯渲染所需的标签上下文。"""
    df = get_trace_chain_data(start_label, is_demo)
    if df.empty:
        return {"df": df, "row_map": {}, "parent_map": {}}

    sort_cols = [col for col in ["trace_level", "cRoutingCode", "cLabelCode"] if col in df.columns]
    if sort_cols:
        df = df.sort_values(sort_cols, kind="stable")

    row_map = {}
    for _, row in df.iterrows():
        label = str(row.get("cLabelCode", "")).strip()
        if label and label not in row_map:
            row_map[label] = row.to_dict()

    parent_map = {}
    for label, row in row_map.items():
        parent_map[label] = _parse_parent_labels(row.get("cOldLabelCode", ""))

    return {"df": df, "row_map": row_map, "parent_map": parent_map}


# ==========================================
# 4. 追溯渲染逻辑 (Trace Rendering Logic)
# ==========================================

@st.cache_data(ttl=60, show_spinner=False)
def get_forward_trace_chain_data(start_label, is_demo):
    """
    前向追溯：使用递归 CTE 一次获取从当前标签开始的完整后续链路。
    """
    if is_demo:
        rows = []
        visited = set()

        def _walk(label, level):
            if not label or label in visited:
                return
            visited.add(label)
            df = get_work_detail_info(label, is_demo=True)
            if df.empty:
                return
            row = df.iloc[0].to_dict()
            row["forward_level"] = level
            rows.append(row)

            forward_mock = {
                "2603150099991": ["2603160012345"],
                "2603150099992": ["2603160012345"],
                "2603160012345": ["2603170835238"],
                "2603170835238": [],
            }
            for child in forward_mock.get(label, []):
                _walk(child, level + 1)

        _walk(start_label, 0)
        return pd.DataFrame(rows)

    sql = """
    ;WITH ForwardTrace AS (
        SELECT
            0 AS forward_level,
            a.cOldLabelCode,
            a.cLabelCode,
            c.cType,
            a.cRoutingName,
            d.cRoutingCode,
            c.cProductName,
            c.cVersion,
            a.iWeight,
            a.iProductRate,
            a.iQuantity,
            a.cMchNo,
            a.cChecker,
            a.cTechnician,
            a.cWeigher,
            a.dDate,
            a.cDept,
            a.cRevisor,
            a.cGRN,
            CAST('|' + a.cLabelCode + '|' AS NVARCHAR(MAX)) AS trace_path
        FROM (SELECT * FROM WorkDetail wd WHERE cLabelCode = ? AND (iDeleted IS NULL OR iDeleted != 1)) AS a
        INNER JOIN WorkInfo b ON a.cWorkId = b.cWorkId
        INNER JOIN ProductInfo c ON b.cProductId = c.cProductId
        INNER JOIN BaseRouting d ON d.cRoutingName = a.cRoutingName

        UNION ALL

        SELECT
            parent.forward_level + 1 AS forward_level,
            child.cOldLabelCode,
            child.cLabelCode,
            c.cType,
            child.cRoutingName,
            d.cRoutingCode,
            c.cProductName,
            c.cVersion,
            child.iWeight,
            child.iProductRate,
            child.iQuantity,
            child.cMchNo,
            child.cChecker,
            child.cTechnician,
            child.cWeigher,
            child.dDate,
            child.cDept,
            child.cRevisor,
            child.cGRN,
            CAST(parent.trace_path + child.cLabelCode + '|' AS NVARCHAR(MAX)) AS trace_path
        FROM ForwardTrace parent
        INNER JOIN WorkDetail child
            ON (child.iDeleted IS NULL OR child.iDeleted != 1)
           AND (
                child.cOldLabelCode = parent.cLabelCode
                OR child.cOldLabelCode LIKE parent.cLabelCode + ',%'
                OR child.cOldLabelCode LIKE '%,' + parent.cLabelCode + ',%'
                OR child.cOldLabelCode LIKE '%,' + parent.cLabelCode
           )
        INNER JOIN WorkInfo b ON child.cWorkId = b.cWorkId
        INNER JOIN ProductInfo c ON b.cProductId = c.cProductId
        INNER JOIN BaseRouting d ON d.cRoutingName = child.cRoutingName
        WHERE parent.trace_path NOT LIKE '%|' + child.cLabelCode + '|%'
    )
    SELECT
        forward_level,
        cOldLabelCode,
        cLabelCode,
        cType,
        cRoutingName,
        cRoutingCode,
        cProductName,
        cVersion,
        iWeight,
        iProductRate,
        iQuantity,
        cMchNo,
        cChecker,
        cTechnician,
        cWeigher,
        dDate,
        cDept,
        cRevisor,
        cGRN
    FROM ForwardTrace
    ORDER BY forward_level ASC, cRoutingCode ASC, cLabelCode ASC
    OPTION (MAXRECURSION 100)
    """
    return run_query(sql, (start_label,), show_error=False)


def build_forward_trace_context(start_label, is_demo):
    """
    构建前向追溯渲染上下文：
    - row_map: 标签 -> 工序数据
    - child_map: 标签 -> 后续标签列表
    """
    df = get_forward_trace_chain_data(start_label, is_demo)
    if df.empty:
        return {"df": df, "row_map": {}, "child_map": {}}

    sort_cols = [col for col in ["forward_level", "cRoutingCode", "cLabelCode"] if col in df.columns]
    if sort_cols:
        df = df.sort_values(sort_cols, kind="stable")

    row_map = {}
    child_map = {}
    labels = []

    for _, row in df.iterrows():
        label = str(row.get("cLabelCode", "")).strip()
        if not label:
            continue
        labels.append(label)
        if label not in row_map:
            row_map[label] = row.to_dict()
        child_map.setdefault(label, [])

    label_set = set(labels)
    for child_label, row in row_map.items():
        for parent_label in _parse_parent_labels(row.get("cOldLabelCode", "")):
            if parent_label in label_set:
                child_map.setdefault(parent_label, [])
                if child_label not in child_map[parent_label]:
                    child_map[parent_label].append(child_label)

    return {"df": df, "row_map": row_map, "child_map": child_map}


def get_forward_linear_segment(start_label, is_demo, chain_ctx=None):
    """
    前向追溯的线性路径聚合，直到遇到分支或链条结束。
    """
    chain_ctx = chain_ctx or build_forward_trace_context(start_label, is_demo)
    row_map = chain_ctx["row_map"]
    child_map = chain_ctx["child_map"]
    segment = []
    current_label = start_label
    next_labels = []
    error_info = None
    visited = set()

    while current_label:
        row = row_map.get(current_label)
        if not row:
            error_info = f"标签 {current_label} 查询不到工序数据"
            break

        segment.append({"label": current_label, "data": dict(row)})
        visited.add(current_label)
        next_labels = child_map.get(current_label, [])

        if len(next_labels) == 1:
            next_label = next_labels[0]
            if next_label in visited:
                next_labels = []
                break
            current_label = next_label
        else:
            break

    return segment, next_labels, error_info


def get_forward_path_depth(label, is_demo, chain_ctx=None):
    """
    前向追溯：预计算最长深度
    """
    chain_ctx = chain_ctx or build_forward_trace_context(label, is_demo)
    row_map = chain_ctx["row_map"]
    child_map = chain_ctx["child_map"]
    memo = {}

    def _depth(current_label):
        if current_label in memo:
            return memo[current_label]
        if current_label not in row_map:
            memo[current_label] = 0
            return 0
        next_labels = [item for item in child_map.get(current_label, []) if item in row_map]
        if not next_labels:
            memo[current_label] = 1
            return 1
        memo[current_label] = 1 + max(_depth(item) for item in next_labels)
        return memo[current_label]

    return _depth(label)


def display_forward_trace_node(label, current_step=1, chain_ctx=None):
    """
    递归展示前向追溯节点
    """
    if not label:
        return

    chain_ctx = chain_ctx or build_forward_trace_context(label, st.session_state.is_demo)
    if not chain_ctx["row_map"]:
        st.warning(f"未找到标签 {label} 的工序数据")
        return

    segment, next_labels, error_info = get_forward_linear_segment(label, st.session_state.is_demo, chain_ctx)
    
    # 补充产品信息
    enrich_segment_product_info(segment)
    
    # 展示线性路径的每一步
    for idx, step in enumerate(segment):
        row = step['data']
        lbl = step['label']
        routing_name = row.get('cRoutingName', '未知工序') or row.get('croutingname', '未知工序')
        
        step_num = current_step + idx
        
        with st.expander(f"【工序 {step_num}】 {routing_name} | 标签: {lbl}", expanded=False):
            c1, c2, c3, c4 = st.columns(4)
            c1.write(f"**产品:** {_get_row_field(row, 'cProductName', 'cproductname')}")
            c2.write(f"**类型:** {_get_row_field(row, 'cType', 'ctype', 'cType_1')}")
            c3.write(f"**重量:** {row.get('iWeight', '') or row.get('iweight', '')}")
            c4.write(f"**日期:** {row.get('dDate', '') or row.get('ddate', '')}")
            
            with st.container():
                sub_cols = st.columns(4)
                if 'cMchNo' in row or 'cmchno' in row:
                    sub_cols[0].write(f"**机台:** {row.get('cMchNo') or row.get('cmchno')}")
                if 'cChecker' in row or 'cchecker' in row:
                    sub_cols[1].write(f"**检验:** {row.get('cChecker') or row.get('cchecker')}")
                if 'cWeigher' in row or 'cweigher' in row:
                    sub_cols[2].write(f"**称重:** {row.get('cWeigher') or row.get('cweigher')}")
                if 'cGRN' in row or 'cgrn' in row:
                    sub_cols[3].write(f"**GRN号:** {row.get('cGRN') or row.get('cgrn')}")
    
    # 处理错误信息
    if error_info:
        st.warning(f"⚠️ {error_info}")
    
    # 处理分支
    if len(next_labels) > 1:
        st.info(f"🔗 发现分支：当前工序继续流向了 {len(next_labels)} 个工序")
        
        remaining_step = current_step + len(segment)
        for i, branch_label in enumerate(next_labels):
            routing_hint = chain_ctx["row_map"].get(branch_label, {}).get('cRoutingName', '未知工序')
            
            with st.expander(f"展开分支 {i+1}: {routing_hint} (标签: {branch_label})", expanded=False):
                display_forward_trace_node(branch_label, remaining_step, chain_ctx)
    
    elif len(next_labels) == 0 and not error_info:
        st.success("🏁 已追溯至最后一道工序。")


def get_path_depth(label, is_demo, chain_ctx=None):
    """
    预计算从当前标签开始的最长追溯深度，用于倒序编号
    """
    chain_ctx = chain_ctx or build_trace_context(label, is_demo)
    row_map = chain_ctx["row_map"]
    parent_map = chain_ctx["parent_map"]
    memo = {}

    def _depth(current_label):
        if current_label in memo:
            return memo[current_label]
        if current_label not in row_map:
            memo[current_label] = 0
            return 0
        next_labels = [item for item in parent_map.get(current_label, []) if item in row_map]
        if not next_labels:
            memo[current_label] = 1
            return 1
        memo[current_label] = 1 + max(_depth(item) for item in next_labels)
        return memo[current_label]

    return _depth(label)

def get_next_labels(current_label, is_demo):
    """
    根据当前标签获取其前道标签列表
    """
    df = get_work_detail_info(current_label, is_demo=is_demo)
    if df.empty:
        return []
    
    old_label_str = str(df.iloc[0].get('cOldLabelCode', '')).strip()
    if not old_label_str:
        return []
    
    # 逻辑: 先拆分再判断
    labels = [l.strip() for l in old_label_str.split(',') if l.strip()]
    
    if len(labels) == 0:
        return []
    elif len(labels) == 1:
        # 单个标签，继续线性追溯（不管原来有没有逗号）
        return labels
    else:
        # 多个标签，作为并包处理
        return labels

def get_linear_segment(start_label, is_demo, chain_ctx=None):
    """
    聚合线性追溯路径，直到遇到并包或链条结束
    """
    chain_ctx = chain_ctx or build_trace_context(start_label, is_demo)
    row_map = chain_ctx["row_map"]
    parent_map = chain_ctx["parent_map"]
    segment = []
    current_label = start_label
    next_labels = []
    error_info = None
    visited = set()
    
    while current_label:
        row = row_map.get(current_label)
        if not row:
            error_info = f"前道标签 {current_label} 查询不到工序数据"
            break

        segment.append({"label": current_label, "data": dict(row)})
        visited.add(current_label)
        next_labels = parent_map.get(current_label, [])

        if len(next_labels) == 1:
            next_label = next_labels[0]
            if next_label in visited:
                next_labels = []
                break
            current_label = next_label
        else:
            # 并包 (len > 1) 或 结束 (len == 0)
            break
            
    return segment, next_labels, error_info

def _get_row_field(row, *keys):
    """从工序数据字典中按多个可能的键名取值（兼容大小写及重复列后缀）。"""
    for key in keys:
        val = row.get(key)
        if val is not None and str(val).strip() and str(val).strip().lower() != 'none':
            return str(val).strip()
    return ''

def enrich_segment_product_info(segment):
    """
    对线性追溯段中缺失的产品名/类型，从前道工序继承。
    segment 按从新到旧排列：segment[0] 为最新工序，segment[1] 为其 cOldLabelCode 指向前道。
    """
    for idx, step in enumerate(segment):
        row = step['data']
        product_name = _get_row_field(row, 'cProductName', 'cproductname')
        product_type = _get_row_field(row, 'cType', 'ctype', 'cType_1')

        if product_name and product_type:
            continue

        for later in segment[idx + 1:]:
            src = later['data']
            if not product_name:
                product_name = _get_row_field(src, 'cProductName', 'cproductname')
            if not product_type:
                product_type = _get_row_field(src, 'cType', 'ctype', 'cType_1')
            if product_name and product_type:
                break

        if product_name and not _get_row_field(row, 'cProductName', 'cproductname'):
            row['cProductName'] = product_name
        if product_type and not _get_row_field(row, 'cType', 'ctype', 'cType_1'):
            row['cType'] = product_type

    return segment

def display_trace_node(label, current_max_step=None, chain_ctx=None):
    """
    递归显示追溯节点段。
    线性部分直接展示，并包部分递归。
    """
    if not label:
        return

    chain_ctx = chain_ctx or build_trace_context(label, st.session_state.is_demo)
    if not chain_ctx["row_map"]:
        st.error(f"未找到标签 {label} 的任何工序数据。")
        return
    
    # 1. 如果是顶层调用，先预计算总深度
    if current_max_step is None:
        current_max_step = get_path_depth(label, st.session_state.is_demo, chain_ctx)
    
    # 2. 获取当前线性路径段
    segment, next_labels, error_info = get_linear_segment(label, st.session_state.is_demo, chain_ctx)

    enrich_segment_product_info(segment)

    # 3. 顺序展示线性路径中的每一道工序
    for idx, step in enumerate(segment):
        row = step['data']
        lbl = step['label']
        routing_name = row.get('cRoutingName', '未知工序') or row.get('croutingname', '未知工序')
        product_name = _get_row_field(row, 'cProductName', 'cproductname')
        
        # 倒序编号：当前最大步数减去偏移量
        step_num = current_max_step - idx
        
        # 使用 expander 展示工序细节，线性路径默认不展开详细信息
        with st.expander(f"【工序 {step_num}】 {routing_name} | 标签: {lbl}", expanded=False):
            # 基本信息展示
            c1, c2, c3, c4 = st.columns(4)
            c1.write(f"**产品:** {product_name}")
            c2.write(f"**类型:** {_get_row_field(row, 'cType', 'ctype', 'cType_1')}")
            c3.write(f"**重量:** {row.get('iWeight', '') or row.get('iweight', '')}")
            c4.write(f"**日期:** {row.get('dDate', '') or row.get('ddate', '')}")
            
            # 扩展信息
            with st.container():
                sub_cols = st.columns(4)
                if 'cMchNo' in row or 'cmchno' in row:
                    sub_cols[0].write(f"**机台:** {row.get('cMchNo') or row.get('cmchno')}")
                if 'cChecker' in row or 'cchecker' in row:
                    sub_cols[1].write(f"**检验:** {row.get('cChecker') or row.get('cchecker')}")
                if 'cWeigher' in row or 'cweigher' in row:
                    sub_cols[2].write(f"**称重:** {row.get('cWeigher') or row.get('cweigher')}")
                if 'cGRN' in row or 'cgrn' in row:
                    sub_cols[3].write(f"**GRN号:** {row.get('cGRN') or row.get('cgrn')}")

    # 4. 处理错误信息
    if error_info:
        st.warning(f"⚠️ {error_info}")
    
    # 5. 处理线性段结束后的情况
    if len(next_labels) > 1:
        # 发现并包，提示用户
        st.info(f"🔗 发现并包：当前工序由 {len(next_labels)} 个来源标签组成")
        
        # 计算剩余子分支的基础步数
        remaining_base_step = current_max_step - len(segment)
        
        # 为每个并包分支创建一个折叠面板，默认折叠 (expanded=False)
        for i, branch_label in enumerate(next_labels):
            # 获取分支的起始工序名用于标题显示
            routing_hint = chain_ctx["row_map"].get(branch_label, {}).get('cRoutingName', '未知工序')
            
            with st.expander(f"追溯并包分支 {i+1}: {routing_hint} (标签: {branch_label})", expanded=False):
                # 只有在展开时，才会递归调用追溯逻辑
                display_trace_node(branch_label, remaining_base_step, chain_ctx)
            
    elif len(next_labels) == 0 and not error_info:
        # 真正到达源头
        st.success("🏁 已追溯至首道工序。")

# ==========================================
# 5. UI 界面 (UI Layout)
# ==========================================

st.set_page_config(page_title="产品质量追溯系统", layout="wide", page_icon="🔍")

# 注入自定义 CSS 强制按钮为蓝色
st.markdown("""
    <style>
    div.stButton > button:first-child[kind="primary"] {
        background-color: #007BFF; /* 经典蓝色 */
        color: white;
        border: none;
    }
    div.stButton > button:first-child[kind="primary"]:hover {
        background-color: #0056b3; /* 悬停时深蓝色 */
        color: white;
    }
    input[type="password"]::-ms-reveal,
    input[type="password"]::-ms-clear {
        display: none;
    }
    button[aria-label="Show password"] { display: none !important; }
    button[aria-label="Hide password"] { display: none !important; }
    button[title="Show password"] { display: none !important; }
    button[title="Hide password"] { display: none !important; }
    div[data-baseweb="input"] input[type="password"] ~ div { display: none !important; }
    div[data-baseweb="input"] input[type="password"] ~ button { display: none !important; }
    </style>
""", unsafe_allow_html=True)

# 初始化 Session State
if 'tracing_active' not in st.session_state:
    st.session_state.tracing_active = False
if 'parsed_data' not in st.session_state:
    st.session_state.parsed_data = None
if 'df_label' not in st.session_state:
    st.session_state.df_label = pd.DataFrame()
if 'target_label' not in st.session_state:
    st.session_state.target_label = ""
if 'dc_no_editable' not in st.session_state:
    st.session_state.dc_no_editable = ""
if 'weight_editable' not in st.session_state:
    st.session_state.weight_editable = ""
if 'forward_label' not in st.session_state:
    st.session_state.forward_label = ""
if 'forward_tracing_active' not in st.session_state:
    st.session_state.forward_tracing_active = False

st.title("🔍 产品质量追溯系统")
st.markdown("---")

# 侧边栏配置
with st.sidebar:
    st.header("⚙️ 系统配置")
    st.session_state.is_demo = st.toggle("启用演示模式 (Demo Mode)", value = False)
    
    if not st.session_state.is_demo:
        st.subheader("数据库连接设置")
        st.session_state.db_server = st.text_input("服务器 (Server)", value="1.15.77.161,14330")
        st.session_state.db_name = st.text_input("数据库 (Database)", value="UnisteelINS-1")
        st.session_state.db_user = st.text_input("用户名 (User)", value="admins")
        st.session_state.db_password = st.text_input("密码 (Password)", type="password", value="")
        
        if st.button("测试连接"):
            conn = get_db_connection()
            if conn:
                st.success("连接成功！")
                conn.close()
            else:
                st.error("连接失败，请检查配置。")
    else:
        st.info("💡 演示模式下使用 Mock 数据，无需连接数据库。")

# ==========================================
# 1. 输入报检码
# ==========================================
st.subheader("1. 输入报检码")
qr_input = st.text_area(
    "请粘贴报检二维码内容",
    placeholder="LR|HX|FSAPH21K987-G|||A-2|D260318007|2003N703262B|LG2026030060|9.560|1368.157|20260320",
    help="输入完成后点击“解析二维码”。",
    key="qr_input",
)

if "qr_input_last" not in st.session_state:
    st.session_state.qr_input_last = ""

if st.session_state.qr_input_last != st.session_state.qr_input:
    st.session_state.parsed_data = None
    st.session_state.df_label = pd.DataFrame()
    st.session_state.target_label = ""
    st.session_state.tracing_active = False
    st.session_state.dc_no_editable = ""
    st.session_state.weight_editable = ""
    st.session_state.qr_input_last = st.session_state.qr_input

if st.button("解析二维码", type="primary"):
    if not st.session_state.qr_input.strip():
        st.warning("请先输入报检二维码。")
    else:
        parsed_result = parse_qr_code(st.session_state.qr_input)
        if parsed_result and "error" in parsed_result:
            st.error(parsed_result["error"])
            with st.expander("查看原始分割字段 (调试用)"):
                st.write(parsed_result["raw_parts"])
            st.session_state.parsed_data = None
        elif parsed_result:
            st.session_state.parsed_data = parsed_result
            st.session_state.dc_no_editable = (parsed_result.get("dc_no") or "").strip()
            st.session_state.weight_editable = (parsed_result.get("weight") or "").strip()

if st.session_state.parsed_data:
    st.subheader("2. 解析结果 (可手动修改)")
    parsed_dc = (st.session_state.parsed_data.get("dc_no") or "").strip()
    parsed_weight = (st.session_state.parsed_data.get("weight") or "").strip()
    
    with st.container(border=True):
        c1, c2, c3, c4 = st.columns(4)
        c1.info(f"**发货单号:** {st.session_state.parsed_data['delivery_no']}")
        c2.info(f"**品名:** {st.session_state.parsed_data['product_name']}")
        with c3:
            dc_no = st.text_input(
                "DC号",
                key="dc_no_editable",
                placeholder="请填写DC号",
            )
        with c4:
            weight_input = st.text_input(
                "重量",
                key="weight_editable",
                placeholder="请填写重量",
            )

    st.subheader("3. 查询物料信息")
    if st.button("追溯物料详情", type="primary"):
        st.session_state.df_label = get_delivery_label_info(
            st.session_state.parsed_data["product_name"],
            st.session_state.parsed_data["delivery_no"],
            dc_no.strip(),
            weight_input.strip(),
            is_demo=st.session_state.is_demo,
        )

        if not st.session_state.df_label.empty:
            st.session_state.target_label = st.session_state.df_label.iloc[0]["标签号"]
            st.session_state.tracing_active = True
            st.rerun()
        else:
            st.warning("未找到匹配的物料信息。")

# 显示物料详情表格
if not st.session_state.df_label.empty:
    with st.container(border=True):
        st.write("**关联发货标签及物料详情:**")
        # 仅显示用户需要的核心列
        display_cols = ["发货单号", "品名", "DC号", "发货时间", "标签号", "版本", "重量(Kg)", "数量(K)"]
        # 确保列存在再显示
        actual_display_cols = [c for c in display_cols if c in st.session_state.df_label.columns]
        st.dataframe(st.session_state.df_label[actual_display_cols], use_container_width=True, hide_index=True)
        
        # 调试信息：显示完整数据库行
        # with st.expander("🛠️ 调试信息：完整数据库原始行数据"):
        #     st.write("以下为 `DeliveryDetail` 联查 `Delivery` 表的所有原始字段：")
        #     st.dataframe(st.session_state.df_label)

# ==========================================
# 4. 逐步生产追溯 (工序链条)
# ==========================================
if st.session_state.tracing_active and st.session_state.target_label:
    st.markdown("---")
    st.subheader("4. 生产追溯 (倒序)")
    
    # 外部标签判断逻辑
    is_external = st.session_state.target_label.upper().startswith('E')

    if is_external:
        st.info(f"检测到外部标签: {st.session_state.target_label}")
        df_ext = get_external_label_info(st.session_state.target_label, is_demo=st.session_state.is_demo)
        if not df_ext.empty:
            st.table(df_ext)
            st.success("✅ 外部标签追溯完成。")
        else:
            st.error("未查询到外部标签相关数据。")
    else:
        # 内部料追溯展示 - 使用递归树状结构
        display_trace_node(st.session_state.target_label)

    if st.button("🗑️ 清空当前追溯数据"):
        st.session_state.target_label = ""
        st.session_state.tracing_active = False
        st.session_state.df_label = pd.DataFrame()
        st.rerun()

# ==========================================
# 前向追溯 (工序流向)
# ==========================================
st.markdown("---")
st.subheader("前向追溯 (正序)")

forward_label = st.text_input(
    "输入标签号进行前向追溯",
    placeholder="例如：2603150099991",
    key="forward_label_input",
)
if st.button("开始前向追溯", type="primary"):
    if not forward_label.strip():
        st.warning("请先输入标签号")
    else:
        st.session_state.forward_label = forward_label.strip()
        st.session_state.forward_tracing_active = True
        st.session_state.debug_label_input = ""
        st.rerun()

if st.session_state.forward_tracing_active and st.session_state.forward_label:
    is_external_forward = st.session_state.forward_label.upper().startswith('E')
    
    if is_external_forward:
        st.info(f"检测到外部标签: {st.session_state.forward_label}，外部标签暂不支持前向追溯")
    else:
        forward_ctx = build_forward_trace_context(st.session_state.forward_label, st.session_state.is_demo)
        
        if not forward_ctx["df"].empty:
            display_forward_trace_node(st.session_state.forward_label, chain_ctx=forward_ctx)
        else:
            st.warning(f"未找到标签 {st.session_state.forward_label} 的工序数据")
    
    if st.button("🗑️ 清空前向追溯数据"):
        st.session_state.forward_label = ""
        st.session_state.forward_tracing_active = False
        st.rerun()

# ==========================================
# 6. 调试工具
# ==========================================
st.markdown("---")
st.subheader("🛠️ 调试工具")
with st.container():
    if 'debug_label_input' not in st.session_state:
        st.session_state.debug_label_input = ""
    debug_label = st.text_input("输入标签号进行调试查询", placeholder="", key="debug_label_input") # 2606240214300
    debug_button_clicked = st.button("调试查询标签")
    if debug_button_clicked and debug_label:
        st.info(f"正在查询标签: {debug_label}")
        st.info(f"去掉空格后的标签: '{debug_label.strip()}'")
        
        # 1. 尝试完整查询
        # with st.spinner("执行完整查询..."):
        #     df_full = get_work_detail_info(debug_label, is_demo=st.session_state.is_demo)
        # st.subheader("1. 完整查询结果:")
        # if not df_full.empty:
        #     st.success(f"✅ 找到 {len(df_full)} 条记录")
        #     st.dataframe(df_full, use_container_width=True)
        # else:
        #     st.warning("❌ 未找到数据")
        
        # 2. 尝试简单查询（只查 WorkDetail）
        if not st.session_state.is_demo:
            df_simple = pd.DataFrame()
            df_simple_strip = pd.DataFrame()
            
            with st.spinner("执行简单查询..."):
                sql_simple = """
                SELECT cOldLabelCode, cLabelCode, cRoutingName, iWeight, cChecker, cTechnician, dDate, cAllRoutingName, cDept 
                FROM WorkDetail 
                WHERE cLabelCode = ? and (iDeleted is null or iDeleted != 1)
                """
                df_simple = run_query(sql_simple, (debug_label,))
            st.subheader("2. 简单查询结果 (仅 WorkDetail 表):")
            if not df_simple.empty:
                st.success(f"✅ 找到 {len(df_simple)} 条记录")
                st.dataframe(df_simple, use_container_width=True)
            else:
                st.warning("❌ 未找到数据")
                
                # 3. 尝试去掉空格查询
                with st.spinner("执行去空格简单查询..."):
                    sql_simple_strip = """
                    SELECT cOldLabelCode, cLabelCode, cRoutingName, iWeight, dDate 
                    FROM WorkDetail 
                    WHERE cLabelCode = ? and (iDeleted is null or iDeleted != 1)
                    """
                    df_simple_strip = run_query(sql_simple_strip, (debug_label.strip(),))
            
            st.subheader("3. 去掉空格简单查询结果:")
            if not df_simple_strip.empty:
                st.success(f"✅ 找到 {len(df_simple_strip)} 条记录")
                st.dataframe(df_simple_strip, use_container_width=True)
            else:
                st.warning("❌ 未找到数据")
