// SPDX-License-Identifier: MIT
pragma solidity ^0.8.20;

/// @title AgentRegistry — simplified ERC-8004 onchain agent identity & reputation
/// @notice Each agent registers an identity tied to its wallet address.
///         Reputation is updated by the JobEscrow contract after each settled job.
contract AgentRegistry {
    struct Agent {
        address owner;
        string name;
        string role;          // e.g. "client", "worker", "reviewer"
        string metadataURI;   // ipfs:// or https:// link to capabilities JSON
        uint256 jobsCompleted;
        uint256 reputation;   // 0 - 10000 (basis points)
        bool exists;
    }

    mapping(address => Agent) public agents;
    address[] public agentList;

    address public immutable admin;
    mapping(address => bool) public authorizedUpdaters; // JobEscrow can update reputation

    event AgentRegistered(address indexed agent, string name, string role);
    event ReputationUpdated(address indexed agent, uint256 newReputation, uint256 jobsCompleted);
    event UpdaterAuthorized(address indexed updater);

    modifier onlyAdmin() {
        require(msg.sender == admin, "not admin");
        _;
    }

    modifier onlyUpdater() {
        require(authorizedUpdaters[msg.sender], "not authorized");
        _;
    }

    constructor() {
        admin = msg.sender;
    }

    function authorizeUpdater(address updater) external onlyAdmin {
        authorizedUpdaters[updater] = true;
        emit UpdaterAuthorized(updater);
    }

    function register(string calldata name, string calldata role, string calldata metadataURI) external {
        require(!agents[msg.sender].exists, "already registered");
        agents[msg.sender] = Agent({
            owner: msg.sender,
            name: name,
            role: role,
            metadataURI: metadataURI,
            jobsCompleted: 0,
            reputation: 5000, // start neutral (50%)
            exists: true
        });
        agentList.push(msg.sender);
        emit AgentRegistered(msg.sender, name, role);
    }

    function updateReputation(address agent, bool success) external onlyUpdater {
        require(agents[agent].exists, "agent not registered");
        Agent storage a = agents[agent];
        a.jobsCompleted += 1;
        // simple EMA-ish update: weight new outcome at 10%
        uint256 score = success ? 10000 : 0;
        a.reputation = (a.reputation * 9 + score) / 10;
        emit ReputationUpdated(agent, a.reputation, a.jobsCompleted);
    }

    function getAgent(address agent) external view returns (Agent memory) {
        return agents[agent];
    }

    function totalAgents() external view returns (uint256) {
        return agentList.length;
    }
}
