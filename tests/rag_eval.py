"""
RAG 检索评估脚本

用法:
    python -m tests.rag_eval          # 运行完整评估
    python -m tests.rag_eval --quick  # 快速模式（只用前5条）
"""
import os
import sys
import json
import time
import argparse
from typing import List, Dict, Set

# 确保项目根目录在 path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from rag.manager import RAGManager


def load_eval_queries(path: str) -> List[Dict]:
    with open(path, 'r', encoding='utf-8') as f:
        return json.load(f)


def _contains_any(text: str, keywords: List[str], min_matches: int = 1) -> bool:
    """检查 text 是否包含 keywords 中至少 min_matches 个词。"""
    matches = sum(1 for kw in keywords if kw.lower() in text.lower())
    return matches >= min_matches


def compute_recall_at_k(results: List[Dict], relevant_keywords: List[str], k: int) -> float:
    """计算 Recall@k：前 k 个结果中命中了多少相关关键词。"""
    if not results or not relevant_keywords:
        return 0.0
    top_k = results[:k]
    matched_kw = set()
    for r in top_k:
        for kw in relevant_keywords:
            if kw.lower() in r['document'].lower():
                matched_kw.add(kw)
    return len(matched_kw) / len(relevant_keywords)


def compute_mrr(results: List[Dict], relevant_keywords: List[str]) -> float:
    """计算 MRR (Mean Reciprocal Rank)：第一个相关结果的排名倒数。"""
    for rank, r in enumerate(results, 1):
        if _contains_any(r['document'], relevant_keywords):
            return 1.0 / rank
    return 0.0


def compute_precision_at_k(results: List[Dict], relevant_keywords: List[str], k: int) -> float:
    """计算 Precision@k：前 k 个结果中有多少至少命中一个关键词。"""
    if not results:
        return 0.0
    top_k = results[:k]
    relevant_count = sum(
        1 for r in top_k if _contains_any(r['document'], relevant_keywords)
    )
    return relevant_count / k


def evaluate(manager: RAGManager, queries: List[Dict],
             k_values: List[int] = [1, 3, 5]) -> Dict:
    """运行完整评估。
    
    Returns:
        {'recall@k': {k: avg}, 'precision@k': {k: avg}, 'mrr': avg, 
         'avg_latency_ms': float, 'per_query': [...], 'total_queries': int}
    """
    results_per_query = []
    total_latency = 0.0
    total_queries = len(queries)

    recall_sums = {k: 0.0 for k in k_values}
    precision_sums = {k: 0.0 for k in k_values}
    mrr_sum = 0.0

    for i, q in enumerate(queries):
        query = q['query']
        relevant_kw = q.get('relevant_texts', [])

        start = time.perf_counter()
        search_results = manager.search(query)
        elapsed = (time.perf_counter() - start) * 1000
        total_latency += elapsed

        per_q = {
            'query': query,
            'num_results': len(search_results),
            'latency_ms': round(elapsed, 1),
            'recall': {},
            'precision': {},
            'mrr': 0.0,
            'top_docs': [r['document'][:60] + '...' for r in search_results[:3]]
        }

        for k in k_values:
            r = compute_recall_at_k(search_results, relevant_kw, k)
            p = compute_precision_at_k(search_results, relevant_kw, k)
            recall_sums[k] += r
            precision_sums[k] += p
            per_q['recall'][f'@{k}'] = round(r, 3)
            per_q['precision'][f'@{k}'] = round(p, 3)

        m = compute_mrr(search_results, relevant_kw)
        mrr_sum += m
        per_q['mrr'] = round(m, 3)

        results_per_query.append(per_q)
        print(f"  [{i+1}/{total_queries}] {query[:40]:40s}  "
              f"R@3={per_q['recall']['@3']:.2f}  "
              f"MRR={per_q['mrr']:.2f}  "
              f"{elapsed:.0f}ms")

    return {
        'recall@k': {f'@{k}': round(recall_sums[k] / total_queries, 3) for k in k_values},
        'precision@k': {f'@{k}': round(precision_sums[k] / total_queries, 3) for k in k_values},
        'mrr': round(mrr_sum / total_queries, 3),
        'avg_latency_ms': round(total_latency / total_queries, 1),
        'per_query': results_per_query,
        'total_queries': total_queries,
    }


def main():
    parser = argparse.ArgumentParser(description='RAG 检索评估')
    parser.add_argument('--quick', action='store_true', help='快速模式（只用前5条）')
    parser.add_argument('--output', type=str, default=None, help='结果输出路径 (JSON)')
    args = parser.parse_args()

    eval_path = os.path.join(os.path.dirname(__file__), 'rag_eval_queries.json')
    if not os.path.exists(eval_path):
        print(f"错误: 找不到评估查询文件 {eval_path}")
        sys.exit(1)

    queries = load_eval_queries(eval_path)
    if args.quick:
        queries = queries[:5]
        print(f"快速模式: 使用前 {len(queries)} 条查询")

    print(f"\n{'='*60}")
    print(f"RAG 检索评估")
    print(f"查询数量: {len(queries)}")
    print(f"{'='*60}\n")

    # 初始化 RAG（不使用 LLM 重写/压缩，纯测检索）
    manager = RAGManager()
    manager.query_rewrite = False
    manager.context_compress = False
    manager.hybrid_search = True
    manager.top_k = 5

    # 构建索引（如果 dataset/ 中有文件但索引未加载）
    try:
        manager._init_components()
    except Exception as e:
        print(f"组件初始化失败: {e}")
        print("请先确保已安装依赖并准备好知识库")
        sys.exit(1)

    if manager.vector_store.index is None or manager.vector_store.index.ntotal == 0:
        print("FAISS 索引为空，正在从 dataset/ 构建...")
        manager._load_registry()
        if manager.doc_registry:
            manager.reload_all()
        else:
            dataset_dir = os.path.join(os.path.dirname(os.path.dirname(__file__)), 'dataset')
            if os.path.isdir(dataset_dir):
                for f in os.listdir(dataset_dir):
                    if f.endswith('.jsonl'):
                        fpath = os.path.join(dataset_dir, f)
                        manager.add_document(fpath, 'jsonl', save=False)
                    elif f.endswith('.pdf'):
                        fpath = os.path.join(dataset_dir, f)
                        try:
                            manager.add_document(fpath, 'pdf', save=False)
                        except Exception as e:
                            print(f"  PDF 加载失败 {f}: {e}")
                manager._save_index()
        print(f"索引构建完成: {manager.vector_store.index.ntotal} 个向量")

    print(f"索引大小: {manager.vector_store.index.ntotal} 个文档块")
    print(f"知识库文档: {len(manager.doc_registry)} 个\n")

    # 运行评估
    print("评估中...")
    report = evaluate(manager, queries)

    # 输出报告
    print(f"\n{'='*60}")
    print(f"评估结果")
    print(f"{'='*60}")
    print(f"Recall@1:  {report['recall@k'].get('@1', 'N/A')}")
    print(f"Recall@3:  {report['recall@k'].get('@3', 'N/A')}")
    print(f"Recall@5:  {report['recall@k'].get('@5', 'N/A')}")
    print(f"Precision@3: {report['precision@k'].get('@3', 'N/A')}")
    print(f"MRR:       {report['mrr']}")
    print(f"平均延迟:  {report['avg_latency_ms']} ms")
    print(f"{'='*60}")

    # 显示最差查询
    worst = sorted(report['per_query'], key=lambda x: x['mrr'])[:3]
    if worst:
        print(f"\n最差 3 条查询:")
        for q in worst:
            print(f"  MRR={q['mrr']:.2f} 查询: {q['query'][:50]}")
            if q['top_docs']:
                print(f"           Top doc: {q['top_docs'][0][:80]}")

    if args.output:
        with open(args.output, 'w', encoding='utf-8') as f:
            json.dump(report, f, ensure_ascii=False, indent=2)
        print(f"\n完整报告已保存到 {args.output}")


if __name__ == '__main__':
    main()
