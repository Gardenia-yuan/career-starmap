"""
Cypher查询模板模块 - cypher_templates.py
封装高频Cypher查询逻辑为参数化模板函数

功能：
1. 岗位-技能关联查询
2. 技能需求趋势分析
3. 薪资分布统计
4. 城市岗位分布
5. 企业招聘偏好
6. 学历-经验关联分析
7. 技能共现网络
8. 时序知识图谱查询

所有函数返回参数化Cypher语句，参数通过neo4j_connector.py传入执行

Author: 知识图谱团队
Version: 1.0.0
"""

import logging
import re
from typing import Dict, List, Tuple, Any, Optional, Union
from dataclasses import dataclass, field
from enum import Enum

logger = logging.getLogger(__name__)


# ==================== 查询分类枚举 ====================

class QueryCategory(str, Enum):
    """查询分类"""
    SKILL_ANALYSIS = "skill_analysis"         # 技能分析
    JOB_ANALYSIS = "job_analysis"             # 岗位分析
    SALARY_ANALYSIS = "salary_analysis"       # 薪资分析
    LOCATION_ANALYSIS = "location_analysis"   # 地域分析
    COMPANY_ANALYSIS = "company_analysis"     # 企业分析
    EDUCATION_ANALYSIS = "education_analysis" # 学历分析
    TREND_ANALYSIS = "trend_analysis"         # 趋势分析
    NETWORK_ANALYSIS = "network_analysis"     # 网络分析
    STATISTICS = "statistics"                 # 统计汇总


@dataclass
class QueryTemplate:
    """查询模板定义"""
    name: str
    category: QueryCategory
    description: str
    cypher_template: str
    parameters: List[str] = field(default_factory=list)
    returns: str = ""


# ==================== 第一部分：岗位-技能关联查询 ====================

def query_skills_by_job(job_name: str = "$job_name") -> str:
    """
    查询某个岗位要求掌握的所有技能
    
    参数:
        job_name: 岗位名称
    
    返回: 技能名称、技能类型列表
    
    示例:
        params = {"job_name": "Java开发工程师"}
    """
    cypher = """
    MATCH (j:Job)-[:REQUIRES]->(s:Skill)
    WHERE j.title = $job_name OR j.name = $job_name
    RETURN s.name AS skill_name, 
           s.skill_type AS skill_type,
           coalesce(j.title, j.name) AS job_name
    ORDER BY s.skill_type, s.name
    """
    return cypher


def query_skills_by_job_with_level(job_name: str = "$job_name") -> str:
    """
    查询某个岗位要求掌握的所有技能及其等级
    
    参数:
        job_name: 岗位名称
    
    返回: 技能名称、技能等级、是否优先条件
    """
    cypher = """
    MATCH (j:Job)-[r:REQUIRES]->(s:Skill)
    WHERE j.title = $job_name OR j.name = $job_name
    RETURN s.name AS skill_name,
           s.skill_type AS skill_type,
           r.skill_level AS skill_level,
           r.preferred AS is_preferred,
           r.post_year AS post_year
    ORDER BY 
        CASE r.skill_level 
            WHEN '高级' THEN 1 
            WHEN '进阶' THEN 2 
            WHEN '基础' THEN 3 
            ELSE 4 
        END,
        r.preferred DESC,
        s.name
    """
    return cypher


def query_jobs_by_skill(skill_name: str = "$skill_name",
                         year: Optional[str] = None,
                         limit: int = 100) -> str:
    """
    查询需要某个技能的所有岗位
    
    参数:
        skill_name: 技能名称
        year: 可选，筛选特定年份
        limit: 返回数量限制
    
    返回: 岗位名称、企业名称、发布年份
    """
    cypher = """
    MATCH (s:Skill {name: $skill_name})<-[:REQUIRES]-(j:Job)
    WHERE $year IS NULL OR j.publish_year = $year
    OPTIONAL MATCH (c:Company)-[:RELEASE_JOB]->(j)
    RETURN coalesce(j.title, j.name) AS job_name,
           c.name AS company_name,
           j.publish_year AS year,
           j.min_salary AS min_salary,
           j.max_salary AS max_salary
    ORDER BY j.publish_year DESC, j.min_salary DESC
    LIMIT $limit
    """
    return cypher


def query_skill_count_by_job(job_name: str = "$job_name") -> str:
    """
    统计某个岗位要求的技能数量
    
    参数:
        job_name: 岗位名称
    
    返回: 技能总数、分类统计
    """
    cypher = """
    MATCH (j:Job)-[:REQUIRES]->(s:Skill)
    WHERE j.title = $job_name OR j.name = $job_name
    RETURN count(DISTINCT s) AS total_skills,
           collect(DISTINCT s.skill_type) AS skill_types,
           $job_name AS job_name
    """
    return cypher


# ==================== 第二部分：技能趋势分析 ====================

def query_skill_trend(skill_name: str = "$skill_name") -> str:
    """
    查询某个技能历年需求趋势
    
    参数:
        skill_name: 技能名称
    
    返回: 年份、需求岗位数量
    """
    cypher = """
    MATCH (j:Job)-[:REQUIRES]->(s:Skill {name: $skill_name})
    WHERE j.publish_year IS NOT NULL
    RETURN j.publish_year AS year, 
           count(j) AS demand_count,
           collect(DISTINCT coalesce(j.title, j.name))[0..5] AS sample_jobs
    ORDER BY year
    """
    return cypher


def query_top_skills_by_year(year: Union[int, str] = "$year",
                               limit: int = 20) -> str:
    """
    查询某年最热门的技能Top N
    
    参数:
        year: 发布年份
        limit: 返回数量
    
    返回: 技能名称、出现次数、技能类型
    """
    cypher = """
    MATCH (j:Job)-[:REQUIRES]->(s:Skill)
    WHERE j.publish_year = $year
    RETURN s.name AS skill_name,
           s.skill_type AS skill_type,
           count(j) AS frequency,
           collect(DISTINCT coalesce(j.title, j.name))[0..5] AS sample_jobs
    ORDER BY frequency DESC
    LIMIT $limit
    """
    return cypher


def query_skill_growth_rate(skill_name: str = "$skill_name") -> str:
    """
    查询某个技能的年增长率
    
    参数:
        skill_name: 技能名称
    
    返回: 年份、需求量、环比增长率
    """
    cypher = """
    MATCH (j:Job)-[:REQUIRES]->(s:Skill {name: $skill_name})
    WHERE j.publish_year IS NOT NULL
    WITH j.publish_year AS year, count(j) AS demand ORDER BY year
    WITH collect({year: year, demand: demand}) AS points
    UNWIND range(0, size(points) - 1) AS i
    WITH points[i] AS current,
         CASE WHEN i = 0 THEN NULL ELSE points[i - 1].demand END AS previous
    RETURN current.year AS year,
           current.demand AS demand,
           CASE WHEN previous IS NULL OR previous = 0 THEN 0.0
                ELSE toFloat(current.demand - previous) / previous * 100
           END AS growth_rate_pct
    ORDER BY year
    """
    return cypher


def query_emerging_skills(start_year: Union[int, str] = "$start_year",
                            end_year: Union[int, str] = "$end_year",
                            threshold: int = 3,
                            limit: int = 20) -> str:
    """
    查询新兴技能（在起始年出现少，结束年出现多的技能）
    
    参数:
        start_year: 起始年份
        end_year: 结束年份
        threshold: 增长阈值
        limit: 返回数量
    
    返回: 技能名称、起始年需求、结束年需求、增长率
    """
    cypher = """
    MATCH (j:Job)-[:REQUIRES]->(s:Skill)
    WHERE j.publish_year IN [$start_year, $end_year]
    WITH s,
         sum(CASE WHEN j.publish_year = $start_year THEN 1 ELSE 0 END) AS start_count,
         sum(CASE WHEN j.publish_year = $end_year THEN 1 ELSE 0 END) AS end_count
    WHERE end_count - start_count >= $threshold
    RETURN s.name AS skill_name,
           s.skill_type AS skill_type,
           start_count,
           end_count,
           end_count - start_count AS growth
    ORDER BY growth DESC
    LIMIT $limit
    """
    return cypher


def query_declining_skills(start_year: Union[int, str] = "$start_year",
                             end_year: Union[int, str] = "$end_year",
                             limit: int = 20) -> str:
    """
    查询衰退技能（需求量下降的技能）
    
    参数:
        start_year: 起始年份
        end_year: 结束年份
        limit: 返回数量
    
    返回: 技能名称、需求变化
    """
    cypher = """
    MATCH (j:Job)-[:REQUIRES]->(s:Skill)
    WHERE j.publish_year IN [$start_year, $end_year]
    WITH s,
         sum(CASE WHEN j.publish_year = $start_year THEN 1 ELSE 0 END) AS start_count,
         sum(CASE WHEN j.publish_year = $end_year THEN 1 ELSE 0 END) AS end_count
    WHERE start_count > end_count
    RETURN s.name AS skill_name,
           s.skill_type AS skill_type,
           start_count,
           end_count,
           start_count - end_count AS decline
    ORDER BY decline DESC
    LIMIT $limit
    """
    return cypher


def query_skill_type_distribution(year: Union[int, str] = "$year") -> str:
    """
    查询某年技能类型分布
    
    参数:
        year: 发布年份
    
    返回: 技能类型、数量、占比
    """
    cypher = """
    MATCH (j:Job)-[:REQUIRES]->(s:Skill)
    WHERE j.publish_year = $year
    WITH coalesce(s.skill_type, '未分类') AS skill_type, count(s) AS skill_count
    WITH collect({skill_type: skill_type, count: skill_count}) AS rows,
         sum(skill_count) AS total
    UNWIND rows AS row
    RETURN row.skill_type AS skill_type,
           row.count AS count,
           CASE WHEN total = 0 THEN 0.0
                ELSE toFloat(row.count) / total * 100
           END AS percentage
    ORDER BY row.count DESC
    """
    return cypher


# ==================== 第三部分：薪资分析 ====================

def query_salary_by_job(job_name: str = "$job_name") -> str:
    """
    查询某个岗位的薪资范围
    
    参数:
        job_name: 岗位名称
    
    返回: 最低薪资、最高薪资、平均薪资
    """
    cypher = """
    MATCH (j:Job)
    WHERE (j.title = $job_name OR j.name = $job_name)
      AND j.min_salary IS NOT NULL AND j.max_salary IS NOT NULL
    RETURN $job_name AS job_name,
           min(j.min_salary) AS min_salary,
           max(j.max_salary) AS max_salary,
           avg((j.min_salary + j.max_salary) / 2.0) AS avg_salary,
           count(j) AS posting_count,
           collect(DISTINCT j.publish_year) AS years
    """
    return cypher


def query_salary_by_skill(skill_name: str = "$skill_name") -> str:
    """
    查询需要某个技能的岗位薪资统计
    
    参数:
        skill_name: 技能名称
    
    返回: 平均最低薪资、平均最高薪资、中位数、岗位数
    """
    cypher = """
    MATCH (j:Job)-[:REQUIRES]->(s:Skill {name: $skill_name})
    WHERE j.min_salary IS NOT NULL AND j.max_salary IS NOT NULL
    RETURN s.name AS skill_name,
           avg(j.min_salary) AS avg_min_salary,
           avg(j.max_salary) AS avg_max_salary,
           percentileCont(j.min_salary, 0.5) AS median_min_salary,
           percentileCont(j.max_salary, 0.5) AS median_max_salary,
           min(j.min_salary) AS min_salary_overall,
           max(j.max_salary) AS max_salary_overall,
           count(j) AS job_count
    """
    return cypher


def query_salary_by_skill_combination(skills: List[str] = None,
                                        match_all: bool = True) -> str:
    """
    查询需要特定技能组合的岗位薪资
    
    参数:
        skills: 技能列表（通过$skills传入）
        match_all: True=必须全部匹配，False=匹配任一
    
    返回: 平均薪资、岗位数
    """
    if match_all:
        cypher = """
        MATCH (j:Job)-[:REQUIRES]->(s:Skill)
        WHERE s.name IN $skills AND j.min_salary IS NOT NULL
        WITH j, collect(DISTINCT s.name) AS matched_skills
        WHERE size(matched_skills) = size($skills)
        RETURN avg(j.min_salary) AS avg_min_salary,
               avg(j.max_salary) AS avg_max_salary,
               min(j.min_salary) AS min_salary,
               max(j.max_salary) AS max_salary,
               count(j) AS job_count
        """
    else:
        cypher = """
        MATCH (j:Job)-[:REQUIRES]->(s:Skill)
        WHERE s.name IN $skills AND j.min_salary IS NOT NULL
        WITH j, collect(DISTINCT s.name) AS matched_skills
        WHERE size(matched_skills) >= 1
        WITH j, matched_skills, size(matched_skills) AS skills_matched
        RETURN avg(j.min_salary) AS avg_min_salary,
               avg(j.max_salary) AS avg_max_salary,
               min(j.min_salary) AS min_salary,
               max(j.max_salary) AS max_salary,
               count(j) AS job_count,
               avg(toFloat(skills_matched)) AS avg_skills_matched
        """
    return cypher


def query_salary_trend_by_skill(skill_name: str = "$skill_name") -> str:
    """
    查询需要某技能的岗位薪资年度变化趋势
    
    参数:
        skill_name: 技能名称
    
    返回: 年份、平均薪资、岗位数
    """
    cypher = """
    MATCH (j:Job)-[:REQUIRES]->(s:Skill {name: $skill_name})
    WHERE j.publish_year IS NOT NULL 
      AND j.min_salary IS NOT NULL 
      AND j.max_salary IS NOT NULL
    RETURN j.publish_year AS year,
           avg(j.min_salary) AS avg_min_salary,
           avg(j.max_salary) AS avg_max_salary,
           percentileCont(j.min_salary, 0.5) AS median_min_salary,
           count(j) AS job_count
    ORDER BY year
    """
    return cypher


def query_salary_distribution(year: Union[int, str] = "$year",
                                salary_bracket: int = 5000) -> str:
    """
    查询某年薪资分布（按薪资区间统计）
    
    参数:
        year: 发布年份
        salary_bracket: 薪资区间宽度
    
    返回: 薪资区间、岗位数
    """
    cypher = """
    MATCH (j:Job)
    WHERE j.publish_year = $year 
      AND j.min_salary IS NOT NULL
    WITH j, 
         toInteger(j.min_salary / $salary_bracket) * $salary_bracket AS bracket
    RETURN bracket AS salary_bracket,
           bracket + $salary_bracket AS salary_bracket_end,
           count(j) AS job_count,
           collect(DISTINCT coalesce(j.title, j.name))[0..3] AS sample_jobs
    ORDER BY bracket
    """
    return cypher


def query_high_salary_skills(min_salary: Union[int, str] = "$min_salary",
                               year: Optional[Union[int, str]] = None,
                               limit: int = 20) -> str:
    """
    查询高薪岗位最常要求的技能
    
    参数:
        min_salary: 最低薪资阈值
        year: 可选，筛选年份
        limit: 返回数量
    
    返回: 技能名称、高薪岗位数
    """
    cypher = """
    MATCH (j:Job)-[:REQUIRES]->(s:Skill)
    WHERE j.min_salary >= $min_salary
      AND ($year IS NULL OR j.publish_year = $year)
    RETURN s.name AS skill_name,
           s.skill_type AS skill_type,
           count(j) AS high_salary_job_count,
           avg(j.min_salary) AS avg_min_salary
    ORDER BY high_salary_job_count DESC
    LIMIT $limit
    """
    return cypher


# ==================== 第四部分：地域分析 ====================

def query_jobs_by_city(city: str = "$city",
                        year: Optional[Union[int, str]] = None,
                        limit: int = 100) -> str:
    """
    查询某城市的所有AI岗位
    
    参数:
        city: 城市名称
        year: 可选，筛选年份
        limit: 返回数量
    
    返回: 岗位名称、企业名称、薪资、技能
    """
    cypher = """
    MATCH (j:Job)-[:WORK_AT]->(w:WorkPlace)
    WHERE w.city CONTAINS $city
      AND ($year IS NULL OR j.publish_year = $year)
    OPTIONAL MATCH (j)-[:REQUIRES]->(s:Skill)
    OPTIONAL MATCH (c:Company)-[:RELEASE_JOB]->(j)
    RETURN coalesce(j.title, j.name) AS job_name,
           c.name AS company_name,
           j.min_salary AS min_salary,
           j.max_salary AS max_salary,
           w.name AS location,
           collect(DISTINCT s.name) AS skills
    ORDER BY j.min_salary DESC
    LIMIT $limit
    """
    return cypher


def query_city_job_count(year: Union[int, str] = "$year",
                           limit: int = 20) -> str:
    """
    查询某年各城市AI岗位数量排名
    
    参数:
        year: 发布年份
        limit: 返回城市数量
    
    返回: 城市、岗位数、平均薪资
    """
    cypher = """
    MATCH (j:Job)-[:WORK_AT]->(w:WorkPlace)
    WHERE j.publish_year = $year
    WITH w.city AS city, 
         count(j) AS job_count,
         avg(j.min_salary) AS avg_min_salary,
         avg(j.max_salary) AS avg_max_salary
    WHERE city IS NOT NULL
    RETURN city,
           job_count,
           avg_min_salary,
           avg_max_salary
    ORDER BY job_count DESC
    LIMIT $limit
    """
    return cypher


def query_skill_by_city(skill_name: str = "$skill_name",
                          limit: int = 20) -> str:
    """
    查询需要某技能的城市分布
    
    参数:
        skill_name: 技能名称
        limit: 返回城市数量
    
    返回: 城市、岗位数
    """
    cypher = """
    MATCH (j:Job)-[:REQUIRES]->(s:Skill {name: $skill_name})
    MATCH (j)-[:WORK_AT]->(w:WorkPlace)
    WHERE w.city IS NOT NULL
    RETURN w.city AS city,
           count(j) AS job_count,
           avg(j.min_salary) AS avg_min_salary
    ORDER BY job_count DESC
    LIMIT $limit
    """
    return cypher


def query_city_skill_profile(city: str = "$city",
                               year: Optional[Union[int, str]] = None,
                               limit: int = 30) -> str:
    """
    查询某城市AI技能需求画像
    
    参数:
        city: 城市名称
        year: 可选，筛选年份
        limit: 返回技能数量
    
    返回: 技能名称、需求数、平均薪资
    """
    cypher = """
    MATCH (j:Job)-[:WORK_AT]->(w:WorkPlace)
    WHERE w.city CONTAINS $city
      AND ($year IS NULL OR j.publish_year = $year)
    MATCH (j)-[:REQUIRES]->(s:Skill)
    RETURN s.name AS skill_name,
           s.skill_type AS skill_type,
           count(j) AS demand_count,
           avg(j.min_salary) AS avg_salary
    ORDER BY demand_count DESC
    LIMIT $limit
    """
    return cypher


def query_city_salary_comparison(skill_name: str = "$skill_name",
                                   limit: int = 15) -> str:
    """
    查询不同城市对同一技能的薪资对比
    
    参数:
        skill_name: 技能名称
        limit: 返回城市数量
    
    返回: 城市、平均薪资、岗位数
    """
    cypher = """
    MATCH (j:Job)-[:REQUIRES]->(s:Skill {name: $skill_name})
    MATCH (j)-[:WORK_AT]->(w:WorkPlace)
    WHERE w.city IS NOT NULL 
      AND j.min_salary IS NOT NULL
    RETURN w.city AS city,
           avg(j.min_salary) AS avg_min_salary,
           avg(j.max_salary) AS avg_max_salary,
           min(j.min_salary) AS min_salary,
           max(j.max_salary) AS max_salary,
           count(j) AS job_count
    ORDER BY avg_min_salary DESC
    LIMIT $limit
    """
    return cypher


# ==================== 第五部分：企业分析 ====================

def query_jobs_by_company(company_name: str = "$company_name",
                            limit: int = 50) -> str:
    """
    查询某个企业发布的所有AI岗位
    
    参数:
        company_name: 企业名称
        limit: 返回数量
    
    返回: 岗位名称、薪资、技能、年份
    """
    cypher = """
    MATCH (c:Company)-[:RELEASE_JOB]->(j:Job)
    WHERE c.name CONTAINS $company_name
    OPTIONAL MATCH (j)-[:REQUIRES]->(s:Skill)
    OPTIONAL MATCH (j)-[:WORK_AT]->(w:WorkPlace)
    RETURN coalesce(j.title, j.name) AS job_name,
           j.min_salary AS min_salary,
           j.max_salary AS max_salary,
           j.publish_year AS year,
           w.name AS location,
           collect(DISTINCT s.name) AS skills
    ORDER BY j.publish_year DESC, j.min_salary DESC
    LIMIT $limit
    """
    return cypher


def query_company_skill_profile(company_name: str = "$company_name",
                                  limit: int = 30) -> str:
    """
    查询企业技能需求画像
    
    参数:
        company_name: 企业名称
        limit: 返回技能数量
    
    返回: 技能名称、需求数
    """
    cypher = """
    MATCH (c:Company)-[:RELEASE_JOB]->(j:Job)-[:REQUIRES]->(s:Skill)
    WHERE c.name CONTAINS $company_name
    RETURN s.name AS skill_name,
           s.skill_type AS skill_type,
           count(j) AS demand_count,
           collect(DISTINCT coalesce(j.title, j.name))[0..5] AS sample_jobs
    ORDER BY demand_count DESC
    LIMIT $limit
    """
    return cypher


def query_company_recruitment_trend(company_name: str = "$company_name") -> str:
    """
    查询企业历年招聘趋势
    
    参数:
        company_name: 企业名称
    
    返回: 年份、岗位数、平均薪资
    """
    cypher = """
    MATCH (c:Company)-[:RELEASE_JOB]->(j:Job)
    WHERE c.name CONTAINS $company_name AND j.publish_year IS NOT NULL
    RETURN j.publish_year AS year,
           count(j) AS job_count,
           avg(j.min_salary) AS avg_min_salary,
           avg(j.max_salary) AS avg_max_salary
    ORDER BY year
    """
    return cypher


def query_top_companies_by_ai_jobs(year: Union[int, str] = "$year",
                                      limit: int = 20) -> str:
    """
    查询某年AI岗位发布最多的企业
    
    参数:
        year: 发布年份
        limit: 返回企业数量
    
    返回: 企业名称、岗位数、平均薪资
    """
    cypher = """
    MATCH (c:Company)-[:RELEASE_JOB]->(j:Job)
    WHERE j.publish_year = $year
    RETURN c.name AS company_name,
           count(j) AS job_count,
           avg(j.min_salary) AS avg_min_salary,
           avg(j.max_salary) AS avg_max_salary,
           collect(DISTINCT coalesce(j.title, j.name))[0..5] AS sample_jobs
    ORDER BY job_count DESC
    LIMIT $limit
    """
    return cypher


def query_company_unique_skills(company_name: str = "$company_name",
                                  year: Union[int, str] = "$year",
                                  limit: int = 20) -> str:
    """
    查询企业特有的技能（其他企业较少要求的技能）
    
    参数:
        company_name: 企业名称
        year: 发布年份
        limit: 返回数量
    
    返回: 技能名称、本企业需求数、全行业需求数、独占度
    """
    cypher = """
    MATCH (c:Company)-[:RELEASE_JOB]->(j:Job)-[:REQUIRES]->(s:Skill)
    WHERE c.name CONTAINS $company_name AND j.publish_year = $year
    WITH s, count(DISTINCT j) AS company_count
    
    MATCH (all_j:Job)-[:REQUIRES]->(s)
    WHERE all_j.publish_year = $year
    WITH s, company_count, count(DISTINCT all_j) AS total_count
    
    RETURN s.name AS skill_name,
           s.skill_type AS skill_type,
           company_count,
           total_count,
           toFloat(company_count) / total_count AS exclusivity_ratio
    ORDER BY exclusivity_ratio DESC
    LIMIT $limit
    """
    return cypher


# ==================== 第六部分：学历与经验分析 ====================

def query_jobs_by_education(education: str = "$education",
                              year: Optional[Union[int, str]] = None,
                              limit: int = 100) -> str:
    """
    查询要求特定学历的岗位
    
    参数:
        education: 学历要求（如"本科"、"硕士"）
        year: 可选，筛选年份
        limit: 返回数量
    
    返回: 岗位名称、企业、薪资、技能
    """
    cypher = """
    MATCH (j:Job)-[:NEED_EDUCATION]->(e:Education)
    WHERE e.name CONTAINS $education
      AND ($year IS NULL OR j.publish_year = $year)
    OPTIONAL MATCH (j)-[:REQUIRES]->(s:Skill)
    OPTIONAL MATCH (c:Company)-[:RELEASE_JOB]->(j)
    RETURN coalesce(j.title, j.name) AS job_name,
           c.name AS company_name,
           e.name AS education_required,
           j.min_salary AS min_salary,
           j.max_salary AS max_salary,
           collect(DISTINCT s.name) AS skills
    ORDER BY j.min_salary DESC
    LIMIT $limit
    """
    return cypher


def query_salary_by_education(year: Union[int, str] = "$year") -> str:
    """
    查询不同学历要求的薪资对比
    
    参数:
        year: 发布年份
    
    返回: 学历、平均薪资、岗位数
    """
    cypher = """
    MATCH (j:Job)-[:NEED_EDUCATION]->(e:Education)
    WHERE j.publish_year = $year 
      AND j.min_salary IS NOT NULL
    RETURN e.name AS education,
           avg(j.min_salary) AS avg_min_salary,
           avg(j.max_salary) AS avg_max_salary,
           percentileCont(j.min_salary, 0.5) AS median_salary,
           count(j) AS job_count
    ORDER BY avg_min_salary DESC
    """
    return cypher


def query_education_distribution(year: Union[int, str] = "$year") -> str:
    """
    查询某年学历要求分布
    
    参数:
        year: 发布年份
    
    返回: 学历、岗位数、占比
    """
    cypher = """
    MATCH (j:Job)-[:NEED_EDUCATION]->(e:Education)
    WHERE j.publish_year = $year
    WITH e.name AS education, count(j) AS education_count
    WITH collect({education: education, count: education_count}) AS rows,
         sum(education_count) AS total
    UNWIND rows AS row
    RETURN row.education AS education,
           row.count AS count,
           CASE WHEN total = 0 THEN 0.0
                ELSE toFloat(row.count) / total * 100
           END AS percentage
    ORDER BY row.count DESC
    """
    return cypher


def query_jobs_by_experience(min_exp: Union[float, str] = "$min_exp",
                              max_exp: Optional[Union[float, str]] = None,
                              limit: int = 100) -> str:
    """
    查询要求特定经验年限的岗位
    
    参数:
        min_exp: 最低经验年限
        max_exp: 最高经验年限（可选）
        limit: 返回数量
    
    返回: 岗位名称、经验要求、薪资
    """
    cypher = """
    MATCH (j:Job)-[r:NEED_EXPERIENCE]->(exp:Experience)
    WHERE r.min_exp_year >= $min_exp
      AND ($max_exp IS NULL OR r.min_exp_year <= $max_exp)
    OPTIONAL MATCH (j)-[:REQUIRES]->(s:Skill)
    RETURN coalesce(j.title, j.name) AS job_name,
           exp.name AS experience_required,
           r.min_exp_year AS min_exp_year,
           j.min_salary AS min_salary,
           j.max_salary AS max_salary,
           collect(DISTINCT s.name)[0..10] AS skills
    ORDER BY j.min_salary DESC
    LIMIT $limit
    """
    return cypher


def query_experience_vs_skills(exp_year: Union[float, str] = "$exp_year",
                                 limit: int = 30) -> str:
    """
    查询不同经验年限要求的技能差异
    
    参数:
        exp_year: 经验年限阈值
        limit: 返回技能数量
    
    返回: 技能名称、初级/高级岗位需求对比
    """
    cypher = """
    MATCH (j_junior:Job)-[r_junior:NEED_EXPERIENCE]->(exp_junior:Experience)
    WHERE r_junior.min_exp_year < $exp_year
    MATCH (j_junior)-[:REQUIRES]->(s:Skill)
    WITH s, count(DISTINCT j_junior) AS junior_count
    
    OPTIONAL MATCH (j_senior:Job)-[r_senior:NEED_EXPERIENCE]->(:Experience),
                   (j_senior)-[:REQUIRES]->(s)
    WHERE r_senior.min_exp_year >= $exp_year
    WITH s, junior_count, count(DISTINCT j_senior) AS senior_count
    
    RETURN s.name AS skill_name,
           s.skill_type AS skill_type,
           junior_count,
           senior_count,
           senior_count + junior_count AS total_count
    ORDER BY total_count DESC
    LIMIT $limit
    """
    return cypher


# ==================== 第七部分：技能共现网络分析 ====================

def query_skill_cooccurrence(skill_name: str = "$skill_name",
                               min_cooccurrence: int = 2,
                               limit: int = 30) -> str:
    """
    查询与某个技能共同出现的其他技能（共现网络）
    
    参数:
        skill_name: 目标技能名称
        min_cooccurrence: 最小共现次数
        limit: 返回数量
    
    返回: 共现技能、共现次数
    """
    cypher = """
    MATCH (s1:Skill {name: $skill_name})<-[:REQUIRES]-(j:Job)-[:REQUIRES]->(s2:Skill)
    WHERE s1 <> s2
    WITH s2, count(j) AS co_count
    WHERE co_count >= $min_cooccurrence
    RETURN s2.name AS co_skill,
           s2.skill_type AS skill_type,
           co_count AS cooccurrence_count
    ORDER BY co_count DESC
    LIMIT $limit
    """
    return cypher


def query_skill_community(limit: int = 50) -> str:
    """
    查询技能社区（基于共现关系的技能聚类）
    
    参数:
        limit: 返回关系数量
    
    返回: 技能对、共现强度
    """
    cypher = """
    MATCH (s1:Skill)<-[:REQUIRES]-(j:Job)-[:REQUIRES]->(s2:Skill)
    WHERE s1.name < s2.name
    WITH s1, s2, count(j) AS co_count
    WHERE co_count >= 3
    RETURN s1.name AS skill_a,
           s2.name AS skill_b,
           co_count AS weight,
           s1.skill_type AS type_a,
           s2.skill_type AS type_b
    ORDER BY weight DESC
    LIMIT $limit
    """
    return cypher


def query_skill_centrality(limit: int = 30) -> str:
    """
    查询技能中心性（与其他技能共现最多的技能）
    
    参数:
        limit: 返回数量
    
    返回: 技能名称、共现技能数、总连接数
    """
    cypher = """
    MATCH (s:Skill)<-[:REQUIRES]-(j:Job)-[:REQUIRES]->(other:Skill)
    WHERE s <> other
    WITH s, count(DISTINCT other) AS unique_connections, 
         count(j) AS total_connections
    RETURN s.name AS skill_name,
           s.skill_type AS skill_type,
           unique_connections,
           total_connections
    ORDER BY unique_connections DESC
    LIMIT $limit
    """
    return cypher


def query_skill_transition(prev_skill: str = "$prev_skill",
                             next_skill: str = "$next_skill") -> str:
    """
    查询从技能A到技能B的岗位迁移（共同需求的岗位）
    
    参数:
        prev_skill: 前置技能
        next_skill: 目标技能
    
    返回: 共同需求的岗位信息
    """
    cypher = """
    MATCH (s1:Skill {name: $prev_skill})<-[:REQUIRES]-(j:Job)-[:REQUIRES]->(s2:Skill {name: $next_skill})
    OPTIONAL MATCH (c:Company)-[:RELEASE_JOB]->(j)
    RETURN coalesce(j.title, j.name) AS job_name,
           c.name AS company_name,
           j.publish_year AS year,
           j.min_salary AS min_salary,
           j.max_salary AS max_salary
    ORDER BY j.publish_year DESC
    """
    return cypher


# ==================== 第八部分：时序知识图谱查询 ====================

def query_temporal_skill_evolution(start_year: Union[int, str] = "$start_year",
                                      end_year: Union[int, str] = "$end_year",
                                      limit: int = 20) -> str:
    """
    查询技能在时间范围内的演变（时序知识图谱核心查询）
    
    参数:
        start_year: 起始年份
        end_year: 结束年份
        limit: 返回技能数量
    
    返回: 技能名称、各年需求变化
    """
    cypher = """
    MATCH (j:Job)-[:REQUIRES]->(s:Skill)
    WHERE j.publish_year >= $start_year AND j.publish_year <= $end_year
    WITH s, j.publish_year AS year, count(j) AS yearly_count
    ORDER BY s.name, year
    WITH s, collect({year: year, count: yearly_count}) AS timeline
    RETURN s.name AS skill_name,
           s.skill_type AS skill_type,
           timeline,
           reduce(total = 0, entry IN timeline | total + entry.count) AS total_demand
    ORDER BY total_demand DESC
    LIMIT $limit
    """
    return cypher


def query_job_requirement_changes(job_keyword: str = "$job_keyword") -> str:
    """
    查询某类岗位技能要求随时间的变化
    
    参数:
        job_keyword: 岗位关键词（模糊匹配岗位名称）
    
    返回: 年份、技能列表、技能数
    """
    cypher = """
    MATCH (j:Job)-[:REQUIRES]->(s:Skill)
    WHERE coalesce(j.title, j.name) CONTAINS $job_keyword
      AND j.publish_year IS NOT NULL
    WITH j.publish_year AS year, 
         collect(DISTINCT s.name) AS skills,
         count(DISTINCT s) AS skill_count
    RETURN year,
           skills,
           skill_count
    ORDER BY year
    """
    return cypher


def query_new_skills_by_year(year: Union[int, str] = "$year") -> str:
    """
    查询某年首次出现的新技能（之前年份未出现）
    
    参数:
        year: 目标年份
    
    返回: 新技能列表
    """
    cypher = """
    MATCH (j:Job)-[:REQUIRES]->(s:Skill)
    WHERE j.publish_year = $year
    WITH DISTINCT s
    
    OPTIONAL MATCH (prev_j:Job)-[:REQUIRES]->(s)
    WHERE prev_j.publish_year < $year
    WITH s, count(prev_j) AS prev_count
    WHERE prev_count = 0
    
    RETURN s.name AS new_skill,
           s.skill_type AS skill_type
    ORDER BY s.skill_type, s.name
    """
    return cypher


def query_disappeared_skills(year: Union[int, str] = "$year") -> str:
    """
    查询某年消失的技能（之前年份出现但该年未出现）
    
    参数:
        year: 目标年份
    
    返回: 消失的技能列表
    """
    cypher = """
    MATCH (prev_j:Job)-[:REQUIRES]->(s:Skill)
    WHERE prev_j.publish_year = $year - 1
    
    OPTIONAL MATCH (curr_j:Job)-[:REQUIRES]->(s)
    WHERE curr_j.publish_year = $year
    
    WITH s, count(curr_j) AS curr_count
    WHERE curr_count = 0
    
    RETURN s.name AS disappeared_skill,
           s.skill_type AS skill_type
    ORDER BY s.skill_type, s.name
    """
    return cypher


# ==================== 第九部分：AI关键词分析 ====================

def query_jobs_by_keyword(keyword: str = "$keyword",
                            limit: int = 100) -> str:
    """
    查询属于某个AI关键词赛道的岗位
    
    参数:
        keyword: AI关键词
        limit: 返回数量
    
    返回: 岗位名称、企业、技能
    """
    cypher = """
    MATCH (j:Job)-[:RELEVANT_KEYWORD]->(k:Keyword)
    WHERE k.name CONTAINS $keyword
    OPTIONAL MATCH (j)-[:REQUIRES]->(s:Skill)
    OPTIONAL MATCH (c:Company)-[:RELEASE_JOB]->(j)
    RETURN coalesce(j.title, j.name) AS job_name,
           c.name AS company_name,
           k.name AS keyword,
           j.publish_year AS year,
           j.min_salary AS min_salary,
           collect(DISTINCT s.name) AS skills
    ORDER BY j.publish_year DESC, j.min_salary DESC
    LIMIT $limit
    """
    return cypher


def query_keyword_trend(keyword: str = "$keyword") -> str:
    """
    查询某个AI关键词赛道的热度趋势
    
    参数:
        keyword: AI关键词
    
    返回: 年份、岗位数
    """
    cypher = """
    MATCH (j:Job)-[:RELEVANT_KEYWORD]->(k:Keyword)
    WHERE k.name CONTAINS $keyword AND j.publish_year IS NOT NULL
    RETURN j.publish_year AS year,
           count(j) AS job_count,
           avg(j.min_salary) AS avg_salary
    ORDER BY year
    """
    return cypher


def query_keyword_skills(keyword: str = "$keyword",
                           limit: int = 30) -> str:
    """
    查询某个AI关键词赛道最常要求的技能
    
    参数:
        keyword: AI关键词
        limit: 返回技能数量
    
    返回: 技能名称、需求数
    """
    cypher = """
    MATCH (j:Job)-[:RELEVANT_KEYWORD]->(k:Keyword)
    WHERE k.name CONTAINS $keyword
    MATCH (j)-[:REQUIRES]->(s:Skill)
    RETURN s.name AS skill_name,
           s.skill_type AS skill_type,
           count(j) AS demand_count
    ORDER BY demand_count DESC
    LIMIT $limit
    """
    return cypher


# ==================== 第十部分：综合统计 ====================

def query_graph_statistics() -> str:
    """
    查询知识图谱整体统计
    
    返回: 各类节点数、关系数
    """
    cypher = """
    MATCH (n) 
    RETURN labels(n)[0] AS node_type, 
           count(n) AS node_count
    UNION ALL
    MATCH ()-[r]->() 
    RETURN type(r) AS node_type, 
           count(r) AS node_count
    """
    return cypher


def query_yearly_summary(year: Union[int, str] = "$year") -> str:
    """
    查询某年度综合统计摘要
    
    参数:
        year: 发布年份
    
    返回: 岗位数、企业数、技能数、城市数、平均薪资
    """
    cypher = """
    MATCH (j:Job {publish_year: $year})
    OPTIONAL MATCH (j)-[:REQUIRES]->(s:Skill)
    OPTIONAL MATCH (c:Company)-[:RELEASE_JOB]->(j)
    OPTIONAL MATCH (j)-[:WORK_AT]->(w:WorkPlace)
    RETURN $year AS year,
           count(DISTINCT j) AS total_jobs,
           count(DISTINCT c) AS total_companies,
           count(DISTINCT s) AS total_skills,
           count(DISTINCT w.city) AS total_cities,
           avg(j.min_salary) AS avg_min_salary,
           avg(j.max_salary) AS avg_max_salary
    """
    return cypher


def query_full_text_search(search_term: str = "$search_term",
                             limit: int = 50) -> str:
    """
    全文搜索岗位（模糊匹配岗位名称、企业名称、技能名称）
    
    参数:
        search_term: 搜索关键词
        limit: 返回数量
    
    返回: 匹配的岗位信息
    """
    cypher = """
    MATCH (j:Job)
    OPTIONAL MATCH (c:Company)-[:RELEASE_JOB]->(j)
    WITH j, head(collect(DISTINCT c)) AS c
    WHERE toLower(coalesce(j.title, j.name, '')) CONTAINS toLower($search_term)
       OR toLower(coalesce(c.name, '')) CONTAINS toLower($search_term)
       OR EXISTS {
           MATCH (j)-[:REQUIRES]->(matched_skill:Skill)
           WHERE toLower(coalesce(matched_skill.name, '')) CONTAINS toLower($search_term)
       }
    OPTIONAL MATCH (j)-[:REQUIRES]->(s:Skill)
    OPTIONAL MATCH (j)-[:WORK_AT]->(w:WorkPlace)
    RETURN coalesce(j.title, j.name) AS job_name,
           c.name AS company_name,
           j.publish_year AS year,
           j.min_salary AS min_salary,
           j.max_salary AS max_salary,
           head(collect(DISTINCT w.name)) AS location,
           collect(DISTINCT s.name) AS skills
    ORDER BY j.publish_year DESC
    LIMIT $limit
    """
    return cypher


# ==================== 查询模板注册表 ====================

# 所有查询模板的注册表，方便动态调用
QUERY_TEMPLATES = {
    # 岗位-技能关联
    "query_skills_by_job": QueryTemplate(
        name="query_skills_by_job",
        category=QueryCategory.SKILL_ANALYSIS,
        description="查询某个岗位要求掌握的所有技能",
        cypher_template=query_skills_by_job(),
        parameters=["job_name"],
        returns="skill_name, skill_type"
    ),
    "query_skills_by_job_with_level": QueryTemplate(
        name="query_skills_by_job_with_level",
        category=QueryCategory.SKILL_ANALYSIS,
        description="查询某个岗位要求的技能及等级",
        cypher_template=query_skills_by_job_with_level(),
        parameters=["job_name"],
        returns="skill_name, skill_level, is_preferred"
    ),
    "query_jobs_by_skill": QueryTemplate(
        name="query_jobs_by_skill",
        category=QueryCategory.SKILL_ANALYSIS,
        description="查询需要某个技能的所有岗位",
        cypher_template=query_jobs_by_skill(),
        parameters=["skill_name", "year", "limit"],
        returns="job_name, company_name, year, salary"
    ),
    
    # 技能趋势
    "query_skill_trend": QueryTemplate(
        name="query_skill_trend",
        category=QueryCategory.TREND_ANALYSIS,
        description="查询某个技能历年需求趋势",
        cypher_template=query_skill_trend(),
        parameters=["skill_name"],
        returns="year, demand_count"
    ),
    "query_top_skills_by_year": QueryTemplate(
        name="query_top_skills_by_year",
        category=QueryCategory.TREND_ANALYSIS,
        description="查询某年最热门技能Top N",
        cypher_template=query_top_skills_by_year(),
        parameters=["year", "limit"],
        returns="skill_name, frequency"
    ),
    "query_emerging_skills": QueryTemplate(
        name="query_emerging_skills",
        category=QueryCategory.TREND_ANALYSIS,
        description="查询新兴技能",
        cypher_template=query_emerging_skills(),
        parameters=["start_year", "end_year", "threshold", "limit"],
        returns="skill_name, growth"
    ),
    
    # 薪资分析
    "query_salary_by_skill": QueryTemplate(
        name="query_salary_by_skill",
        category=QueryCategory.SALARY_ANALYSIS,
        description="查询需要某技能的岗位薪资统计",
        cypher_template=query_salary_by_skill(),
        parameters=["skill_name"],
        returns="avg_min_salary, avg_max_salary, median"
    ),
    "query_salary_by_skill_combination": QueryTemplate(
        name="query_salary_by_skill_combination",
        category=QueryCategory.SALARY_ANALYSIS,
        description="查询技能组合的薪资",
        cypher_template=query_salary_by_skill_combination(),
        parameters=["skills"],
        returns="avg_salary, job_count"
    ),
    "query_high_salary_skills": QueryTemplate(
        name="query_high_salary_skills",
        category=QueryCategory.SALARY_ANALYSIS,
        description="查询高薪岗位最常要求的技能",
        cypher_template=query_high_salary_skills(),
        parameters=["min_salary", "year", "limit"],
        returns="skill_name, high_salary_job_count"
    ),
    
    # 地域分析
    "query_jobs_by_city": QueryTemplate(
        name="query_jobs_by_city",
        category=QueryCategory.LOCATION_ANALYSIS,
        description="查询某城市的所有AI岗位",
        cypher_template=query_jobs_by_city(),
        parameters=["city", "year", "limit"],
        returns="job_name, company, salary, skills"
    ),
    "query_city_skill_profile": QueryTemplate(
        name="query_city_skill_profile",
        category=QueryCategory.LOCATION_ANALYSIS,
        description="查询某城市AI技能需求画像",
        cypher_template=query_city_skill_profile(),
        parameters=["city", "year", "limit"],
        returns="skill_name, demand_count"
    ),
    "query_city_salary_comparison": QueryTemplate(
        name="query_city_salary_comparison",
        category=QueryCategory.LOCATION_ANALYSIS,
        description="查询不同城市对同一技能的薪资对比",
        cypher_template=query_city_salary_comparison(),
        parameters=["skill_name", "limit"],
        returns="city, avg_salary, job_count"
    ),
    
    # 企业分析
    "query_company_skill_profile": QueryTemplate(
        name="query_company_skill_profile",
        category=QueryCategory.COMPANY_ANALYSIS,
        description="查询企业技能需求画像",
        cypher_template=query_company_skill_profile(),
        parameters=["company_name", "limit"],
        returns="skill_name, demand_count"
    ),
    "query_top_companies_by_ai_jobs": QueryTemplate(
        name="query_top_companies_by_ai_jobs",
        category=QueryCategory.COMPANY_ANALYSIS,
        description="查询AI岗位发布最多的企业",
        cypher_template=query_top_companies_by_ai_jobs(),
        parameters=["year", "limit"],
        returns="company_name, job_count"
    ),
    
    # 学历分析
    "query_salary_by_education": QueryTemplate(
        name="query_salary_by_education",
        category=QueryCategory.EDUCATION_ANALYSIS,
        description="查询不同学历要求的薪资对比",
        cypher_template=query_salary_by_education(),
        parameters=["year"],
        returns="education, avg_salary, job_count"
    ),
    "query_education_distribution": QueryTemplate(
        name="query_education_distribution",
        category=QueryCategory.EDUCATION_ANALYSIS,
        description="查询学历要求分布",
        cypher_template=query_education_distribution(),
        parameters=["year"],
        returns="education, count, percentage"
    ),
    
    # 网络分析
    "query_skill_cooccurrence": QueryTemplate(
        name="query_skill_cooccurrence",
        category=QueryCategory.NETWORK_ANALYSIS,
        description="查询技能共现关系",
        cypher_template=query_skill_cooccurrence(),
        parameters=["skill_name", "min_cooccurrence", "limit"],
        returns="co_skill, cooccurrence_count"
    ),
    "query_skill_centrality": QueryTemplate(
        name="query_skill_centrality",
        category=QueryCategory.NETWORK_ANALYSIS,
        description="查询技能中心性",
        cypher_template=query_skill_centrality(),
        parameters=["limit"],
        returns="skill_name, unique_connections"
    ),
    
    # 综合统计
    "query_yearly_summary": QueryTemplate(
        name="query_yearly_summary",
        category=QueryCategory.STATISTICS,
        description="查询某年度综合统计",
        cypher_template=query_yearly_summary(),
        parameters=["year"],
        returns="total_jobs, total_companies, total_skills, avg_salary"
    ),
    "query_full_text_search": QueryTemplate(
        name="query_full_text_search",
        category=QueryCategory.STATISTICS,
        description="全文搜索岗位",
        cypher_template=query_full_text_search(),
        parameters=["search_term", "limit"],
        returns="job_name, company, skills"
    ),
}


# 上面保留手写的详细元数据；同时把其余已定义的公开模板补入
# 注册表。原实现只注册了 20/45 个函数，使 get_template/list_templates
# 对合法模板返回 None 或遗漏结果。参数顺序直接来自 Cypher 占位符，
# 避免注册元数据与实际查询漂移。
_ADDITIONAL_TEMPLATE_CATEGORIES = {
    "query_skill_count_by_job": QueryCategory.SKILL_ANALYSIS,
    "query_skill_growth_rate": QueryCategory.TREND_ANALYSIS,
    "query_declining_skills": QueryCategory.TREND_ANALYSIS,
    "query_skill_type_distribution": QueryCategory.TREND_ANALYSIS,
    "query_salary_by_job": QueryCategory.SALARY_ANALYSIS,
    "query_salary_trend_by_skill": QueryCategory.SALARY_ANALYSIS,
    "query_salary_distribution": QueryCategory.SALARY_ANALYSIS,
    "query_city_job_count": QueryCategory.LOCATION_ANALYSIS,
    "query_skill_by_city": QueryCategory.LOCATION_ANALYSIS,
    "query_jobs_by_company": QueryCategory.COMPANY_ANALYSIS,
    "query_company_recruitment_trend": QueryCategory.COMPANY_ANALYSIS,
    "query_company_unique_skills": QueryCategory.COMPANY_ANALYSIS,
    "query_jobs_by_education": QueryCategory.EDUCATION_ANALYSIS,
    "query_jobs_by_experience": QueryCategory.EDUCATION_ANALYSIS,
    "query_experience_vs_skills": QueryCategory.EDUCATION_ANALYSIS,
    "query_skill_community": QueryCategory.NETWORK_ANALYSIS,
    "query_skill_transition": QueryCategory.NETWORK_ANALYSIS,
    "query_temporal_skill_evolution": QueryCategory.TREND_ANALYSIS,
    "query_job_requirement_changes": QueryCategory.TREND_ANALYSIS,
    "query_new_skills_by_year": QueryCategory.TREND_ANALYSIS,
    "query_disappeared_skills": QueryCategory.TREND_ANALYSIS,
    "query_jobs_by_keyword": QueryCategory.JOB_ANALYSIS,
    "query_keyword_trend": QueryCategory.TREND_ANALYSIS,
    "query_keyword_skills": QueryCategory.SKILL_ANALYSIS,
    "query_graph_statistics": QueryCategory.STATISTICS,
}


def _register_additional_templates() -> None:
    for template_name, category in _ADDITIONAL_TEMPLATE_CATEGORIES.items():
        template_func = globals()[template_name]
        cypher = template_func()
        parameters = list(dict.fromkeys(
            re.findall(r"\$([A-Za-z_]\w*)", cypher)
        ))
        doc_lines = [
            line.strip()
            for line in (template_func.__doc__ or "").splitlines()
            if line.strip()
        ]
        QUERY_TEMPLATES[template_name] = QueryTemplate(
            name=template_name,
            category=category,
            description=doc_lines[0] if doc_lines else template_name,
            cypher_template=cypher,
            parameters=parameters,
        )


_register_additional_templates()


def get_template(template_name: str) -> Optional[QueryTemplate]:
    """获取查询模板"""
    return QUERY_TEMPLATES.get(template_name)


def list_templates(category: Optional[QueryCategory] = None) -> List[QueryTemplate]:
    """列出所有查询模板"""
    templates = list(QUERY_TEMPLATES.values())
    if category:
        templates = [t for t in templates if t.category == category]
    return templates


def print_template_summary():
    """打印所有查询模板摘要"""
    print("\n" + "=" * 70)
    print("📋 Cypher查询模板总览")
    print("=" * 70)
    
    for category in QueryCategory:
        templates = list_templates(category)
        if templates:
            print(f"\n[{category.value}]")
            for t in templates:
                print(f"  • {t.name}")
                print(f"    描述: {t.description}")
                print(f"    参数: {t.parameters}")
                print(f"    返回: {t.returns}")


# ==================== 使用示例 ====================

if __name__ == "__main__":
    # 打印所有模板摘要
    print_template_summary()
    
    # 示例：使用查询模板
    print("\n" + "=" * 70)
    print("示例：查询模板使用")
    print("=" * 70)
    
    # 示例1：查询岗位技能
    print("\n1. 查询岗位技能:")
    cypher = query_skills_by_job()
    print(f"Cypher: {cypher[:200]}...")
    print(f"参数: {{\"job_name\": \"Java开发工程师\"}}")
    
    # 示例2：查询技能趋势
    print("\n2. 查询技能趋势:")
    cypher = query_skill_trend()
    print(f"Cypher: {cypher[:200]}...")
    print(f"参数: {{\"skill_name\": \"Python\"}}")
    
    # 示例3：查询技能共现
    print("\n3. 查询技能共现:")
    cypher = query_skill_cooccurrence()
    print(f"Cypher: {cypher[:200]}...")
    print(f"参数: {{\"skill_name\": \"Python\", \"min_cooccurrence\": 3, \"limit\": 20}}")
    
    # 示例4：查询高薪技能
    print("\n4. 查询高薪技能:")
    cypher = query_high_salary_skills()
    print(f"Cypher: {cypher[:200]}...")
    print(f"参数: {{\"min_salary\": 30000, \"limit\": 20}}")
